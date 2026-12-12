"""
执行引擎：把工作流 JSON 变成一次真实的 landlab 模拟。
====================================================

工作流 JSON 结构（version 1）::

    {
      "version": 1,
      "name": "青藏场景",
      "grid":  {"type": "RasterModelGrid", "params": {...}},     # 可省略=沿用当前网格
      "terrain": {"mode": "noise", "amplitude": 10, "slope": 0.01, "slope_dir": "S", "seed": 42},
      "boundary": "south_open" | "all_closed" | "default",
      "time": {"dt": 250.0, "n_steps": 800, "refresh_every": 10, "history_every": 5},
      "steps": [
        {"id": "s1", "kind": "component", "component": "FastscapeEroder",
         "params": {...}, "when": "every_step"},     # every_step | once_at_start | once_at_end
        {"id": "p1", "kind": "plugin", "plugin": "青藏高原式抬升",
         "params": {...}, "when": "every_step"}
      ],
      "outputs": {"dir": "results", "formats": ["ascii", "netcdf"], "river_min_area": 1e5}
    }

引擎职责：
1. 建网格 / 初始地形 / 边界条件（或沿用 Workspace 现有网格）
2. 实例化组件前按 _info 自动补齐必填字段
3. 时间循环：every_step 步骤按列表顺序逐步执行，进度/日志/高程快照通过回调抛出
4. 循环结束跑 once_at_end（分析类组件），再按需导出
5. stop_flag 置真则安全中断
"""

from __future__ import annotations

import inspect
import os
import traceback
from functools import partial

import numpy as np

from .i18n import tr


_PHASES = ("once_at_start", "every_step", "once_at_end")


def normalize_steps(steps: list) -> list[dict]:
    """修复旧工作流缺失/重复的步骤 ID，保留其余显式 ID 和原始数据。"""
    reserved = {s.get("id") for s in steps if s.get("id")}
    used = set()
    normalized = []
    next_id = 1
    for raw in steps:
        step = dict(raw)
        step.setdefault("kind", "component")
        if not step.get("id") or step["id"] in used:
            while f"s{next_id}" in reserved:
                next_id += 1
            step["id"] = f"s{next_id}"
            next_id += 1
        used.add(step["id"])
        normalized.append(step)
    return normalized


def _grid_classes() -> dict:
    """建网格时再导入 landlab，避免启动界面就被组件包堵住。"""
    from landlab import (RasterModelGrid, HexModelGrid, VoronoiDelaunayGrid,
                         RadialModelGrid, FramedVoronoiGrid, IcosphereGlobalGrid)
    return {
        "RasterModelGrid": RasterModelGrid,
        "HexModelGrid": HexModelGrid,
        "VoronoiDelaunayGrid": VoronoiDelaunayGrid,
        "RadialModelGrid": RadialModelGrid,
        "FramedVoronoiGrid": FramedVoronoiGrid,
        "IcosphereGlobalGrid": IcosphereGlobalGrid,
    }


def _landlab_components():
    import landlab.components as llc
    return llc


class Engine:
    """无状态执行器：run(workflow, workspace, callbacks) 一次调用完成一次模拟。"""

    def __init__(self, workspace, plugins: dict, log=print, progress=None,
                 snapshot=None, stop_flag=None):
        """
        workspace : Workspace（提供 grid 与日志）
        plugins   : {插件名: PluginSpec}
        progress  : callable(当前步, 总步数)
        snapshot  : callable() 每次刷新时取高程数组副本回调（worker 里发信号）
        stop_flag : 有 .stop 属性的对象或 callable，返回 bool
        """
        self.ws = workspace
        self.plugins = plugins
        self._log = log
        self._progress = progress or (lambda i, n: None)
        self._snapshot = snapshot or (lambda: None)
        self._stop = stop_flag or (lambda: False)
        self._step_actions = {}

    # -------------------------------------------------- 工具
    def _stopped(self) -> bool:
        v = self._stop
        return v() if callable(v) else bool(getattr(v, "stop", False))

    def log(self, msg: str):
        self._log(msg)

    # -------------------------------------------------- 主入口
    def run(self, wf: dict):
        log = self.log
        ws = self.ws
        # 即使新任务在解析参数或建网格时失败，也不能沿用上次的完成状态。
        ws.reset_run_state()
        log(tr("=== 开始运行工作流: {0} ===").format(wf.get("name", "未命名")))
        time_cfg = wf.get("time", {})
        dt = float(time_cfg.get("dt", 1.0))
        n_steps = int(time_cfg.get("n_steps", 1))
        if not np.isfinite(dt) or dt <= 0 or n_steps <= 0:
            raise ValueError(tr("时间步长和步数必须是有限正数"))
        refresh_every = max(1, int(time_cfg.get("refresh_every", 10)))
        history_every = max(1, int(time_cfg.get("history_every", 5)))
        phases = {key: [] for key in _PHASES}
        for step in normalize_steps(wf.get("steps", [])):
            when = step.get("when", "every_step")
            if when not in phases or step["kind"] not in ("component", "plugin"):
                raise ValueError(tr("步骤 {0} 的类型或执行时机无效").format(step["id"]))
            phases[when].append(step)
        start_steps, loop_steps, end_steps = (phases[key] for key in _PHASES)

        # 沿用网格时不重置当前地形（旧文件可能仍携带初始化参数）。
        reuse = bool(wf.get("grid")) and not wf.get("grid_rebuild", True)
        if wf.get("grid") and not reuse:
            self._build_grid(wf["grid"])
        elif reuse and not ws.has_grid:
            raise RuntimeError("工作流要求沿用当前网格，但当前没有任何网格")
        if not ws.has_grid:
            raise RuntimeError("尚无网格：请先新建网格或在工作流中包含 grid 配置")
        if wf.get("boundary"):
            self._apply_boundary(wf["boundary"])
        if wf.get("terrain") and not reuse:
            ws.init_terrain(**wf["terrain"])

        log(tr("步骤: 启动前 {0} | 循环 {1} | 结束 {2} | dt={3} x {4} 步").format(
            len(start_steps), len(loop_steps), len(end_steps), dt, n_steps))

        comps = {}
        last_snapshot = -1

        def cancelled():
            if not ws.interrupted and self._stopped():
                ws.interrupted = True
                log(tr("用户中断于第 {0}/{1} 步").format(ws.steps_done, n_steps))
            return ws.interrupted

        try:
            ws.dt = dt
            for s in start_steps:
                if cancelled():
                    break
                self._exec_step(s, comps, dt=dt)

            for i in range(n_steps):
                if cancelled():
                    break
                # 保证每一整步内各组件都执行完，避免留下半个时间步的地形。
                for s in loop_steps:
                    self._exec_step(s, comps, dt=dt)
                ws.steps_done = i + 1
                if (i + 1) % history_every == 0 or i == 0:
                    z = ws.at_node["topographic__elevation"]
                    ws.history.append((i + 1, float(np.nanmean(z)), float(np.nanmax(z))))
                # 最后一帧等结束步骤做完再取，不要重复发出相同帧。
                if (i + 1) % refresh_every == 0 and i + 1 < n_steps:
                    self._snapshot()
                    last_snapshot = i + 1
                self._progress(i + 1, n_steps)

            # 结束步骤也可能修改地形；用户停止后不可再计算。
            for s in end_steps:
                if cancelled():
                    break
                self._exec_step(s, comps, dt=dt)

            z = ws.at_node["topographic__elevation"]
            log(tr("最终地形: 平均 {0} m, 最大 {1} m").format(f"{np.nanmean(z):.1f}", f"{np.nanmax(z):.1f}"))
            if last_snapshot != ws.steps_done:
                self._snapshot()
            # 中断仍可导出最后一个完整时间步；回调或导出失败不得标记成功。
            if wf.get("outputs", {}).get("dir"):
                self._export(wf["outputs"])
            if not ws.interrupted:
                log(tr("=== 运行完成 ==="))
                ws.completed_name = wf.get("name") or ""
        except Exception:
            log(tr("运行出错") + ":\n" + traceback.format_exc())
            raise
        finally:
            self._step_actions.clear()
            ws.components = comps

    # -------------------------------------------------- 网格与边界
    def _build_grid(self, cfg: dict):
        gtype = cfg.get("type", "RasterModelGrid")
        params = dict(cfg.get("params", {}))
        if cfg.get("dem_file"):
            self._load_dem(cfg["dem_file"])
            return
        # VoronoiDelaunayGrid：由 GUI 传来的抽象参数展开为随机 x/y 点位
        if "__npts__" in params:
            import numpy as _np
            npts = int(params.pop("__npts__", 400))
            width = float(params.pop("__width__", 10000.0))
            height = float(params.pop("__height__", 8000.0))
            rng = _np.random.default_rng(42)
            params["x"] = rng.uniform(0, width, npts)
            params["y"] = rng.uniform(0, height, npts)
        cls = _grid_classes().get(gtype)
        if cls is None:
            raise ValueError(f"未知网格类型: {gtype}")
        grid = cls(**params)
        grid.add_zeros("topographic__elevation", at="node")
        shown = {k: (f"<数组 {len(v)} 点>" if isinstance(v, np.ndarray) else v)
                 for k, v in params.items()}
        self.ws.set_grid(grid, {"type": gtype, "params": shown})
        self.log(tr("新网格: {0}, 节点数 {1}").format(gtype, grid.number_of_nodes))

    def _load_dem(self, path: str):
        from landlab.io import esri_ascii
        nodata = -9999.0
        with open(path, encoding="utf-8-sig") as f:
            for _ in range(6):
                parts = f.readline().split()
                if len(parts) == 2 and parts[0].lower() == "nodata_value":
                    nodata = float(parts[1])
                    break
            f.seek(0)
            grid = esri_ascii.load(f, at="node", name="topographic__elevation")
        params = {"dem": path, "nodata_value": nodata, "shape": list(map(int, grid.shape)),
                  "xy_spacing": float(grid.dx),
                  "xy_of_lower_left": list(map(float, grid.xy_of_lower_left))}
        self.ws.set_grid(grid, {"type": "RasterModelGrid(来自DEM)", "params": params})
        self.log(tr("DEM 已导入: {0} ({1} 节点)").format(path, grid.number_of_nodes))

    def _apply_boundary(self, mode: str):
        g = self.ws.grid
        if not hasattr(g, "status_at_node") or not hasattr(g, "set_closed_boundaries_at_grid_edges"):
            self.log("  (skip boundary: unsupported grid)")
            return
        if mode == "all_closed":
            g.set_closed_boundaries_at_grid_edges(True, True, True, True)
            self.log(tr("边界: 四周封闭"))
        elif mode == "south_open":
            g.set_closed_boundaries_at_grid_edges(True, True, True, True)
            bottom = np.where(g.node_y == g.node_y.min())[0]
            g.status_at_node[bottom] = g.BC_NODE_IS_FIXED_VALUE   # 固定值=开放出水口
            self.log(tr("边界: 四周封闭 + 南缘开放出水口（教程默认）"))

    # -------------------------------------------------- 步骤执行
    def _exec_step(self, step: dict, comps: dict, dt: float = None):
        kind = step.get("kind", "component")
        if kind == "component":
            self._run_component(step, comps, dt)
        elif kind == "plugin":
            self._run_plugin(step)

    def _run_component(self, step: dict, comps: dict, dt: float = None):
        name = step["component"]
        sid = step.get("id", name)
        # 每个步骤在一次运行中只检测一次接口；新任务换网格时不复用绑定方法。
        if sid in self._step_actions:
            self._step_actions[sid]()
            return
        params = step.get("params", {}) or {}
        cls = getattr(_landlab_components(), name, None)
        if cls is None:
            raise ValueError(f"landlab 中找不到组件: {name}")

        # 自动补必填输入字段（_info 的键即字段名）
        for fname, finfo in getattr(cls, "_info", {}).items():
            if ("in" in finfo.get("intent", "") and not finfo.get("optional", False)
                    and finfo.get("mapping", "node") == "node"):
                dtype = finfo.get("dtype", float)
                if fname not in self.ws.grid.at_node:
                    self.ws.ensure_field(fname, "node", dtype)

        if sid not in comps:
            comps[sid] = cls(self.ws.grid, **params)
            self.log(tr("实例化组件 {0} (id={1})").format(name, sid))

        style = step.get("step_style") or self._detect_style(cls)
        comp = comps[sid]
        if style == "analysis":
            action = partial(self._run_analysis, comp, name)
        else:
            method = getattr(comp, style, None)
            if method is None:
                raise RuntimeError(f"组件 {name} 缺少步进方法 {style}")
            action = self._bind_step(method, dt)
        self._step_actions[sid] = action
        action()

    @staticmethod
    def _bind_step(method, dt):
        if dt is None:
            return method
        try:
            params = inspect.signature(method).parameters
        except (TypeError, ValueError):
            return partial(method, dt)
        if "dt" in params and params["dt"].kind == inspect.Parameter.KEYWORD_ONLY:
            return partial(method, dt=dt)
        if "dt" in params or any(p.kind == p.VAR_POSITIONAL for p in params.values()):
            return partial(method, dt)
        return method

    @staticmethod
    def _detect_style(cls) -> str:
        if hasattr(cls, "run_one_step_basic"):
            return "run_one_step_basic"
        if hasattr(cls, "run_one_step"):
            return "run_one_step"
        if hasattr(cls, "update"):
            return "update"
        return "analysis"

    def _run_analysis(self, comp, name: str):
        """分析类组件：依次尝试 calculate_* / calc_* 方法，再回退 run_one_step()。"""
        candidates = [m for m in dir(comp) if m.startswith(("calculate_", "calc_"))]
        if hasattr(comp, "run_one_step"):
            candidates.append("run_one_step")
        for m in candidates:
            method = getattr(comp, m)
            if not callable(method):
                continue
            try:
                signature = inspect.signature(method)
            except (ValueError, TypeError):
                signature = None  # 少量扩展方法不暴露签名，仍尝试执行。
            if signature is not None:
                try:
                    signature.bind()
                except TypeError:
                    continue  # 仅跳过确实需要额外参数的辅助方法。
            try:
                method()
            except Exception as e:
                # 真实计算失败（含方法内部的 TypeError）不能吞掉并标成成功。
                self.log(tr("分析 {0}.{1}() 失败: {2}").format(name, m, e))
                raise
            self.log(tr("分析完成: {0}.{1}()").format(name, m))
            return
        self.log(tr("分析组件 {0} 无可用计算方法，已实例化（输出字段可直接查看）").format(name))

    def _run_plugin(self, step: dict):
        pname = step["plugin"]
        spec = self.plugins.get(pname)
        if spec is None:
            raise ValueError(f"找不到插件功能: {pname}（是否忘记重载插件？）")
        spec.fn(self.ws, step.get("params", {}) or {})

    # -------------------------------------------------- 导出
    def _export(self, cfg: dict):
        from .exporter import export_all
        from .plugin_loader import app_root
        out_dir = cfg.get("dir", "results")
        if not os.path.isabs(out_dir):
            out_dir = os.path.join(app_root(), out_dir)
        export_all(self.ws.grid, output_dir=out_dir,
                   dem_formats=cfg.get("formats", ["ascii"]),
                   river_min_area=cfg.get("river_min_area", 1e5), log=self.log)


def sanitize_workflow_params(params: dict, schema_params: list = None) -> dict:
    """把 GUI 表单收集的参数转成 landlab 可接受的类型（str数字转数字等）。"""
    out = {}
    typed = {p["name"]: p.get("type") for p in (schema_params or [])}
    for k, v in params.items():
        t = typed.get(k)
        if t in ("float",) and isinstance(v, str):
            out[k] = float(v)
        elif t in ("int",) and isinstance(v, str) and v.strip():
            out[k] = int(float(v))
        else:
            out[k] = v
    return out


def validate_workflow_dependencies(wf: dict, schemas: dict = None) -> list[dict]:
    """检查工作流步骤之间的字段依赖关系（DAG 拓扑依赖预检）。

    返回依赖缺失列表:
        [{"step_index": int, "step_id": str, "component": str,
          "missing_field": str, "field_doc": str, "suggestion": str}]
    """
    if schemas is None:
        from .introspection import scan_all_components
        schemas = scan_all_components()

    # 倒查：哪个组件可以产生某个字段 -> {field_name: [comp_name, ...]}
    producers = {}
    for comp_name, s in schemas.items():
        for out_f in s.get("output_fields", []):
            fname = out_f.get("name")
            if fname:
                producers.setdefault(fname, []).append(comp_name)

    preferred_producers = {
        "drainage_area": "PriorityFloodFlowRouter / FlowAccumulator",
        "flow__receiver_node": "PriorityFloodFlowRouter / FlowAccumulator",
        "flow__upstream_node_order": "PriorityFloodFlowRouter / FlowAccumulator",
        "surface_water__discharge": "PriorityFloodFlowRouter / FlowAccumulator",
        "topographic__steepest_slope": "PriorityFloodFlowRouter / FlowDirectorSteepest",
        "soil__depth": "ExponentialWeatherer",
    }

    available = {"topographic__elevation"}
    issues = []

    # 启动、循环、结束分阶段执行；提示仍对应用户看到的原始行号。
    steps = list(enumerate(wf.get("steps", [])))
    order = {phase: i for i, phase in enumerate(_PHASES)}
    steps.sort(key=lambda row: order.get(row[1].get("when", "every_step"), 1))
    for idx, step in steps:
        kind = step.get("kind", "component")
        if kind != "component":
            continue
        cname = step.get("component")
        schema = schemas.get(cname)
        if not schema:
            continue

        for inf in schema.get("input_fields", []):
            if "in" in inf.get("intent", "") and not inf.get("optional", False):
                fname = inf.get("name")
                if fname and fname not in available:
                    sugg = preferred_producers.get(fname)
                    if not sugg:
                        cand = producers.get(fname, [])
                        sugg = ", ".join(cand[:2]) if cand else "相应前置计算组件"
                    issues.append({
                        "step_index": idx + 1,
                        "step_id": step.get("id", cname),
                        "component": cname,
                        "missing_field": fname,
                        "field_doc": inf.get("doc", ""),
                        "suggestion": sugg,
                    })

        # 该组件成功执行后产生 output_fields
        for outf in schema.get("output_fields", []):
            if "out" in outf.get("intent", ""):
                available.add(outf.get("name"))

    return issues


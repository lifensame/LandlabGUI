"""
参数扫描批量实验：固定其他条件，对一个组件参数取一系列值分别完整跑一遍，
收集每次的最终统计与坡度-面积分箱曲线，供 GUI 对比绘图与导出 CSV。
"""

from __future__ import annotations

import copy

import numpy as np

from .engine import Engine
from .i18n import tr
from .workspace import Workspace


def find_numeric_param(base_wf: dict, step_id: str, param_name: str):
    """校验 step/param 存在且为数值类型，返回其当前值。"""
    for s in base_wf.get("steps", []):
        if s.get("id") == step_id:
            v = (s.get("params") or {}).get(param_name)
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                raise ValueError(f"参数 {param_name} 不是数值，无法扫描")
            return v
    raise ValueError(f"找不到步骤 {step_id}")


def make_values(lo: float, hi: float, n: int, log_scale: bool = False) -> list:
    """生成扫描值序列（线性/对数）。"""
    n = max(2, int(n))
    if log_scale:
        if lo <= 0 or hi <= 0:
            raise ValueError("对数扫描要求参数值 > 0")
        return list(np.geomspace(lo, hi, n))
    return list(np.linspace(lo, hi, n))


def _run_single_sim(val, base_wf: dict, step_id: str, param_name: str, plugins: dict,
                    stop=None) -> dict | None:
    """执行单个参数值的独立模拟并提取统计指标。"""
    if stop is not None and stop():
        return None
    wf = copy.deepcopy(base_wf)
    wf.pop("outputs", None)            # 扫描过程不落盘导出
    wf["name"] = f"扫描[{param_name}={val:.4g}]"
    base_val = find_numeric_param(base_wf, step_id, param_name)
    typed_val = float(val) if isinstance(base_val, float) else \
        (int(round(val)) if isinstance(base_val, int) else val)
    for s in wf.get("steps", []):
        if s.get("id") == step_id:
            s.setdefault("params", {})[param_name] = typed_val

    ws = Workspace()
    ws.log_fn = lambda *_: None        # 静默
    eng = Engine(ws, plugins, log=lambda *_: None, stop_flag=stop)
    eng.run(wf)
    if ws.interrupted:
        return None  # 只比较完整实验，不能把截断的结果当作某个参数的终值。

    z = np.asarray(ws.at_node["topographic__elevation"], dtype=float)
    if not np.isfinite(z).all():
        raise ValueError("高程场出现 NaN/Inf（参数组合不稳定）")
    from .plots import slope_area_binned
    shape = getattr(ws.grid, "shape", None)
    if shape and len(shape) == 2 and shape[0] * shape[1] == z.size:
        step = max(1, int(np.ceil(max(shape) / 120)))
        z2d = z.reshape(shape)[::step, ::step]
    else:
        z2d = z[: 120 * 120].reshape(120, -1) if z.size >= 14400 else \
            z.reshape(1, -1)
    return {
        "value": float(typed_val),
        "mean": float(np.nanmean(z)),
        "max": float(np.nanmax(z)),
        "min": float(np.nanmin(z)),
        "relief": float(np.nanmax(z) - np.nanmin(z)),
        "z2d": z2d.astype(np.float32),
        "sa": slope_area_binned(ws),
    }


def run_sweep(base_wf: dict, step_id: str, param_name: str, values: list,
              plugins: dict, log=print, progress=None, stop=None,
              workers: int = 1) -> list:
    """
    对每个 value 深拷贝工作流并完整运行，返回结果列表::

        [{"value": v, "mean": .., "max": .., "min": .., "relief": ..,
          "z2d": 降采样二维数组(缩略图), "sa": (面积, 坡度) 分箱曲线或 None}]

    workers: 并发工作线程数（默认 1 为顺序执行；>1 时多任务并行）。
    stop: callable() -> bool，返回 True 时中断扫描（已完成的结果照常返回）。
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    # 不改全局 logging 级别：扫描不应吞掉其他线程的日志。
    find_numeric_param(base_wf, step_id, param_name)
    if not base_wf.get("grid") or not base_wf.get("grid_rebuild", True):
        raise ValueError(tr("参数扫描要求工作流包含网格配置（载入预设后即可扫描）；"
                            "当前工作流沿用交互网格，无法复现建网格"))
    total = len(values)
    results = {}
    completed = 0

    def cancelled():
        return stop is not None and stop()

    def collect(index, run):
        nonlocal completed
        try:
            result = run()
        except Exception as e:
            log(tr("扫描 {0} = {1} 失败，已跳过: {2}").format(
                param_name, f"{values[index]:.4g}", f"{type(e).__name__}: {e}"))
        else:
            if result is None:
                return
            results[index] = result
            log(tr("✓ 完成 {0}/{1}: {2} = {3}").format(
                completed + 1, total, param_name, f"{result['value']:.4g}"))
        completed += 1
        if progress:
            progress(completed, total)

    def simulate(i):
        return _run_single_sim(values[i], base_wf, step_id, param_name, plugins, stop)

    if progress:
        progress(0, total)
    if workers > 1 and total > 1:
        log(tr("启动并行参数扫描: {0} 组, workers={1} ...").format(total, workers))
        with ThreadPoolExecutor(max_workers=min(workers, total)) as executor:
            futures = {}
            for i in range(total):
                if cancelled():
                    break
                futures[executor.submit(simulate, i)] = i
            # 正在计算的组会在本步结束时响应停止。仍收集已完整跑完的组，
            # 不因 as_completed 返回顺序而丢失或打乱结果。
            for future in as_completed(futures):
                collect(futures[future], future.result)
    else:
        for i in range(total):
            if cancelled():
                break
            collect(i, lambda: simulate(i))

    if completed < total:
        log(tr("扫描已中断，保留 {0} 组结果").format(len(results)))
    else:
        log(tr("扫描完成: {0} 共 {1} 组 (有效 {2} 组)").format(param_name, total, len(results)))
    return [results[i] for i in sorted(results)]

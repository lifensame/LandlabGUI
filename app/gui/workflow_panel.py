"""
工作流面板：时间配置 + 步骤列表（增删/排序/编辑参数）+ 输出配置。
左侧组件树双击 -> add_step(entry)；to_workflow() 打包为引擎可执行的 dict。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
                               QWidget)

from .form_builder import ParamForm

from ..core.i18n import tr

_WHEN_LABEL = {"every_step": "每步", "once_at_start": "开始一次", "once_at_end": "结束一次"}


def _when_disp(k):
    return tr(_WHEN_LABEL.get(k, "每步"))


class StepEditDialog(QDialog):
    """编辑单个步骤：参数表单 + 执行时机。"""

    def __init__(self, step: dict, params_def: list, field_names: list, parent=None):
        super().__init__(parent)
        step_label = step.get("component") or step.get("plugin") or "?"
        from ..core import i18n
        if step.get("kind") == "component":
            step_label = i18n.display_name(step_label)
        self.setWindowTitle(tr("编辑步骤: ") + step_label)
        self.resize(560, 640)
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        # 参数区放滚动容器：参数再多也不会溢出窗口
        from PySide6.QtWidgets import QScrollArea
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.form = ParamForm(params_def, field_names, self,
                              comp_name=step.get("component") or step.get("plugin"),
                              advanced_split=(step.get("kind") == "component"))
        scroll.setWidget(self.form)
        lay.addWidget(scroll, stretch=1)
        self.form.set_values(step.get("params", {}))
        f = QFormLayout()
        self.when_combo = QComboBox()
        for k, zh in [(k, tr(zh)) for k, zh in _WHEN_LABEL.items()]:
            self.when_combo.addItem(tr(zh), k)
        cur = step.get("when", "every_step")
        idx = self.when_combo.findData(cur)
        self.when_combo.setCurrentIndex(idx if idx >= 0 else 0)
        f.addRow(tr("执行时机"), self.when_combo)
        lay.addLayout(f)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def result_params(self):
        return self.form.values(), self.when_combo.currentData()


class WorkflowPanel(QWidget):
    def __init__(self, workspace, registry, on_changed=None, parent=None):
        super().__init__(parent)
        self.ws = workspace
        self.registry = registry
        self.on_changed = on_changed
        self.steps: list[dict] = []
        self._seq = 0
        # 工作流级网格配置（来自预设/文件载入；交互建网格后默认沿用现有网格）
        self.grid_cfg = None
        self.terrain_cfg = None
        self.boundary_cfg = None

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)

        # ---- 运行控制（精炼专业控制栏） ----
        run_row = QHBoxLayout()
        run_row.setSpacing(10)
        self.btn_run_big = QPushButton(tr("开始运行工作流 (F5)"))
        self.btn_run_big.setMinimumHeight(38)
        self._style_run_idle = """
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #10b981, stop:1 #059669);
                color: #ffffff;
                border: 1px solid #34d399;
                border-radius: 6px;
                font-weight: 600;
                font-size: 13px;
                padding: 6px 18px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #059669, stop:1 #047857);
                border-color: #6ee7b7;
            }
            QPushButton:pressed {
                background: #065f46;
            }
            QPushButton:disabled {
                background: #181d26;
                color: #4b5563;
                border-color: #242c38;
            }
        """
        self._style_stop_idle = """
            QPushButton {
                background: #1f1719;
                color: #f87171;
                border: 1px solid #4a1d24;
                border-radius: 6px;
                font-weight: 600;
                font-size: 12px;
                padding: 6px 14px;
            }
            QPushButton:hover {
                background: #33181e;
                border-color: #f87171;
                color: #ffffff;
            }
            QPushButton:disabled {
                background: #181d26;
                color: #4b5563;
                border-color: #242c38;
            }
        """
        self._style_stop_active = """
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #ef4444, stop:1 #dc2626);
                color: #ffffff;
                border: 1px solid #f87171;
                border-radius: 6px;
                font-weight: 600;
                font-size: 12px;
                padding: 6px 14px;
            }
            QPushButton:hover {
                background: #dc2626;
            }
            QPushButton:pressed {
                background: #b91c1c;
            }
        """
        self.btn_run_big.setStyleSheet(self._style_run_idle)
        self.btn_stop_big = QPushButton(tr("停止"))
        self.btn_stop_big.setMinimumHeight(38)
        self.btn_stop_big.setStyleSheet(self._style_stop_idle)
        self.btn_stop_big.setEnabled(False)
        run_row.addWidget(self.btn_run_big, stretch=3)
        run_row.addWidget(self.btn_stop_big, stretch=1)
        root.addLayout(run_row)

        # ---- 工作流名称（随保存/报告/AI 一起走） ----
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        name_row.addWidget(QLabel(tr("工作流名称")))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("未命名"))
        name_row.addWidget(self.name_edit, stretch=1)
        root.addLayout(name_row)

        # ---- 网格与时间 ----
        h_top = QHBoxLayout()
        h_top.setSpacing(10)
        gb_g = QGroupBox(tr("网格来源"))
        fg = QVBoxLayout(gb_g)
        fg.setSpacing(8)
        self.rebuild_check = QCheckBox(tr("运行时按下方配置重建网格"))
        self.rebuild_check.setToolTip(tr("勾选后每次运行都会新建网格（预设场景用）；\n"
                                      "不勾选则沿用当前网格，可反复运行累积演化。"))
        self.rebuild_check.setEnabled(False)
        fg.addWidget(self.rebuild_check)
        self.grid_desc = QLabel(tr("（尚未配置网格 —— 请 菜单[网格]->新建网格 或载入预设）"))
        self.grid_desc.setWordWrap(True)
        self.grid_desc.setStyleSheet("color: #60a5fa; background: #162030; border: 1px solid #1e293b; border-radius: 6px; padding: 6px 10px; font-size: 11px;")
        fg.addWidget(self.grid_desc)
        fg.addStretch(1)
        h_top.addWidget(gb_g, stretch=1)

        gb_t = QGroupBox(tr("时间循环"))
        ft = QFormLayout(gb_t)
        ft.setVerticalSpacing(8)
        self.dt = QDoubleSpinBox()
        self.dt.setDecimals(3)
        self.dt.setRange(0.001, 1e9)
        self.dt.setValue(250.0)
        ft.addRow(tr("时间步长 dt (yr)"), self.dt)
        self.n_steps = QSpinBox()
        self.n_steps.setRange(1, 10_000_000)
        self.n_steps.setValue(100)
        ft.addRow(tr("总步数"), self.n_steps)
        self.refresh_every = QSpinBox()
        self.refresh_every.setRange(1, 100000)
        self.refresh_every.setValue(10)
        ft.addRow(tr("画面刷新间隔(步)"), self.refresh_every)
        self.history_every = QSpinBox()
        self.history_every.setRange(1, 100000)
        self.history_every.setValue(5)
        self.history_every.setToolTip(tr("每隔多少步记录一次平均/最大高程（演化历史图与实验报告用）"))
        ft.addRow(tr("历史记录间隔(步)"), self.history_every)
        h_top.addWidget(gb_t, stretch=1)
        root.addLayout(h_top)

        # ---- 输出配置 ----
        gb_o = QGroupBox(tr("运行后导出（可选）"))
        fo = QFormLayout(gb_o)
        fo.setVerticalSpacing(8)
        self.do_export = QCheckBox(tr("模拟结束后自动导出"))
        fo.addRow(self.do_export)
        self.out_dir = QLineEdit("gui_results")
        fo.addRow(tr("输出目录"), self.out_dir)
        self.fmt_ascii = QCheckBox("ASCII(.asc)")
        self.fmt_ascii.setChecked(True)
        self.fmt_netcdf = QCheckBox("NetCDF(.nc)")
        self.fmt_netcdf.setChecked(True)
        self.fmt_vtk = QCheckBox("VTK(.vtk)")
        self.fmt_obj = QCheckBox("OBJ(.obj)")
        hfmt = QHBoxLayout()
        for w in (self.fmt_ascii, self.fmt_netcdf, self.fmt_vtk, self.fmt_obj):
            hfmt.addWidget(w)
        fo.addRow(tr("DEM格式"), hfmt)
        self.river_area = QDoubleSpinBox()
        self.river_area.setDecimals(1)
        self.river_area.setRange(0, 1e12)
        self.river_area.setValue(1e5)
        fo.addRow(tr("河网汇水阈值(m²)"), self.river_area)
        root.addWidget(gb_o)

        # ---- 步骤列表 ----
        gb_s = QGroupBox(tr("处理步骤（自上而下，每个时间步按顺序执行）"))
        vs = QVBoxLayout(gb_s)
        vs.setSpacing(8)
        self.step_list = QListWidget()
        self.step_list.itemDoubleClicked.connect(self._edit_step)
        vs.addWidget(self.step_list)
        btns = QHBoxLayout()
        btns.setSpacing(8)

        b_edit = QPushButton(tr("编辑参数"))
        b_edit.setStyleSheet("font-weight: 600; color: #58a6ff; border-color: #1e3a8a;")
        b_edit.clicked.connect(self._edit_step)

        b_up = QPushButton(tr("上移"))
        b_up.clicked.connect(lambda: self._move(-1))

        b_down = QPushButton(tr("下移"))
        b_down.clicked.connect(lambda: self._move(1))

        b_del = QPushButton(tr("删除"))
        b_del.setStyleSheet("color: #f87171; border-color: #4a1d24;")
        b_del.clicked.connect(self._delete_step)

        b_clear = QPushButton(tr("清空全部"))
        b_clear.setStyleSheet("color: #94a3b8; border-color: #2e3646;")
        b_clear.clicked.connect(self._clear_steps)

        btns.addWidget(b_edit)
        btns.addWidget(b_up)
        btns.addWidget(b_down)
        btns.addStretch(1)
        btns.addWidget(b_del)
        btns.addWidget(b_clear)
        vs.addLayout(btns)

        hint = QLabel(tr("提示：双击步骤可编辑参数；在左侧双击组件或插件即可添加到工作流"))
        hint.setStyleSheet("color: #64748b; font-size: 11px;")
        hint.setWordWrap(True)
        vs.addWidget(hint)
        root.addWidget(gb_s, stretch=1)

    def set_running(self, running: bool):
        """同步顶部大按钮的可用态（主窗口 _set_running 调用）。"""
        self.btn_run_big.setEnabled(not running)
        self.btn_stop_big.setEnabled(running)
        if running:
            self.btn_stop_big.setStyleSheet(self._style_stop_active)
        else:
            self.btn_stop_big.setStyleSheet(self._style_stop_idle)

    # ------------------------------------------------ 网格配置
    def set_grid_config(self, grid_cfg: dict, terrain_cfg: dict | None, boundary: str | None,
                        from_dialog: bool = True):
        """记录网格配置；交互建网格(from_dialog=True)默认沿用当前网格不重建。"""
        self.grid_cfg = grid_cfg
        self.terrain_cfg = terrain_cfg
        self.boundary_cfg = boundary
        self.rebuild_check.setChecked(not from_dialog)
        self.rebuild_check.setEnabled(True)
        g = grid_cfg.get("params", {})
        desc = grid_cfg.get("type", "?")
        if grid_cfg.get("dem_file"):
            import os
            desc += f" ← DEM: {os.path.basename(grid_cfg['dem_file'])}"
        elif g:
            desc += f"  {g}"
        self.grid_desc.setText(desc)

    # ------------------------------------------------ 步骤管理
    def add_step(self, entry):
        used = {step.get("id") for step in self.steps}
        self._seq += 1
        while f"s{self._seq}" in used:
            self._seq += 1
        when = "once_at_end" if entry.is_analysis else "every_step"
        step = {"id": f"s{self._seq}", "kind": entry.kind,
                "component" if entry.kind == "component" else "plugin": entry.name,
                "params": {p["name"]: p["default"] for p in entry.params_def
                           if not p["name"].startswith("__") and p.get("default") is not None},
                "when": when}
        if entry.kind == "component":
            step["step_style"] = (entry.schema or {}).get("step_style", "run_one_step")
        self.steps.append(step)
        self._refresh_list()
        self.ws.log(tr("已添加步骤: {0} ({1})").format(entry.name, _when_disp(when)))

    def _selected_row(self) -> int:
        r = self.step_list.currentRow()
        return r if 0 <= r < len(self.steps) else -1

    def _edit_step(self, *_):
        r = self._selected_row()
        if r < 0:
            return
        step = self.steps[r]
        entry = self.registry.get(step.get("component") or step.get("plugin"))
        if entry is None:
            QMessageBox.warning(self, tr("错误"), tr("找不到该功能的定义（组件或插件可能已移除）"))
            return
        dlg = StepEditDialog(step, entry.params_def, self.ws.field_names(), self)
        if dlg.exec():
            try:
                params, when = dlg.result_params()
            except ValueError as e:
                QMessageBox.warning(self, tr("参数错误"), str(e))
                return
            step["params"] = params
            step["when"] = when
            self._refresh_list()

    def _delete_step(self):
        r = self._selected_row()
        if r >= 0:
            del self.steps[r]
            self._refresh_list()

    def _clear_steps(self):
        self.steps.clear()
        self._refresh_list()

    def _move(self, delta: int):
        r = self._selected_row()
        nr = r + delta
        if 0 <= r < len(self.steps) and 0 <= nr < len(self.steps):
            self.steps[r], self.steps[nr] = self.steps[nr], self.steps[r]
            self._refresh_list()
            self.step_list.setCurrentRow(nr)

    def _refresh_list(self):
        from ..core import i18n
        self.step_list.clear()
        for i, s in enumerate(self.steps):
            name = s.get("component") or s.get("plugin") or "?"
            tag = tr("组件") if s["kind"] == "component" else tr("插件")
            display = i18n.display_name(name) if s["kind"] == "component" else name
            timing = _when_disp(s.get('when', 'every_step'))
            item = QListWidgetItem(
                f"{i + 1:02d}.  [{tag}] {display}   •   {timing}")
            item.setData(Qt.UserRole, name)
            item.setToolTip(f"ID: {s.get('id', '')} | {timing}")
            self.step_list.addItem(item)
        if callable(self.on_changed):
            self.on_changed()

    # ------------------------------------------------ 工作流打包/装载
    def to_workflow(self, name=None) -> dict:
        wf = {"version": 1,
              "name": name or self.name_edit.text().strip() or tr("未命名"),
              "time": {"dt": float(self.dt.value()), "n_steps": int(self.n_steps.value()),
                       "refresh_every": int(self.refresh_every.value()),
                       "history_every": int(self.history_every.value())},
              "steps": [dict(s) for s in self.steps]}
        if self.grid_cfg:
            # 网格配置始终保存；是否"运行时重建"由 rebuild 标志决定
            wf["grid"] = self.grid_cfg
            wf["grid_rebuild"] = self.rebuild_check.isChecked()
            if self.rebuild_check.isChecked():
                if self.terrain_cfg:
                    wf["terrain"] = self.terrain_cfg
                if self.boundary_cfg:
                    wf["boundary"] = self.boundary_cfg
        if self.do_export.isChecked():
            wf["outputs"] = {"dir": self.out_dir.text().strip() or "gui_results",
                             "formats": [f for f, cb in
                                         [("ascii", self.fmt_ascii), ("netcdf", self.fmt_netcdf),
                                          ("vtk", self.fmt_vtk), ("obj", self.fmt_obj)]
                                         if cb.isChecked()],
                             "river_min_area": float(self.river_area.value())}
        return wf

    def load_workflow(self, wf: dict):
        t = wf.get("time", {})
        self.name_edit.setText(str(wf.get("name") or ""))
        self.dt.setValue(float(t.get("dt", 250.0)))
        self.n_steps.setValue(int(t.get("n_steps", 100)))
        refresh = int(t.get("refresh_every", 10))
        self.refresh_every.setValue(refresh)
        # 旧工作流（v2.1.0 之前没有 history_every）沿用原有推导规则，行为保持不变
        self.history_every.setValue(int(t.get("history_every", max(1, refresh // 2))))
        from ..core.engine import normalize_steps
        self.steps = normalize_steps(wf.get("steps", []))
        self._seq = 0
        self._refresh_list()
        if wf.get("grid"):
            self.set_grid_config(wf["grid"], wf.get("terrain"), wf.get("boundary"),
                                 from_dialog=not wf.get("grid_rebuild", True))
        else:
            self.grid_cfg, self.terrain_cfg, self.boundary_cfg = None, None, None
            self.grid_desc.setText(tr("（沿用当前网格）"))
            self.rebuild_check.setChecked(False)
        out = wf.get("outputs")
        self.do_export.setChecked(bool(out))
        if out:
            self.out_dir.setText(out.get("dir", "gui_results"))
            fmts = out.get("formats", ["ascii"])
            self.fmt_ascii.setChecked("ascii" in fmts)
            self.fmt_netcdf.setChecked("netcdf" in fmts)
            self.fmt_vtk.setChecked("vtk" in fmts)
            self.fmt_obj.setChecked("obj" in fmts)
            self.river_area.setValue(float(out.get("river_min_area", 1e5)))

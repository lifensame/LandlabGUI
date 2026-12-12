"""
运行历史面板：自动记录每次运行快照，支持 A/B 对比与回滚继续演化。
"""

from __future__ import annotations

from copy import deepcopy
import datetime

import numpy as np
import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from PySide6.QtCore import QIODevice, QSaveFile, Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDoubleSpinBox, QFileDialog,
                               QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from ..core.comparison import Change, RasterLayout
from ..core.i18n import tr
from . import style


class RunSnapshot:
    """一次运行的快照（内存中，最多保留 MAX 条）。"""

    MAX = 20

    def __init__(self, name, z, grid_info, wf, history, *, ws=None, number=0, online_key=None):
        self.name = name
        self.number = number
        self.time = datetime.datetime.now()
        self.z = np.array(z, copy=True).reshape(-1)  # keep sub-mm differences at high elevations
        self.grid_info = deepcopy(grid_info or {})
        self.wf = deepcopy(wf or {})
        self.history = list(history or [])
        self.steps_done = getattr(ws, "steps_done", self.history[-1][0] if self.history else 0)
        self.interrupted = getattr(ws, "interrupted", False)
        grid = getattr(ws, "grid", None)
        statuses = getattr(grid, "status_at_node", None)
        self.status = np.array(statuses, copy=True) if statuses is not None else None
        self.layout = RasterLayout.capture(self.grid_info, self.z.size, grid, online_key)
        self.z2d = self.z.reshape(self.layout.shape) if self.layout is not None else None
        # Cache once: refreshing a list of large snapshots shouldn't scan every DEM.
        mask = np.isfinite(self.z)
        missing = self.grid_info.get("params", {}).get("nodata_value")
        if missing is not None:
            mask &= self.z != missing
        self.mean = float(self.z.mean(where=mask, dtype=float)) if mask.any() else None

    @property
    def label(self):
        value = f"{self.mean:.1f}" if self.mean is not None else "—"
        return f"#{self.number}  {self.time:%H:%M:%S}  {self.name} ({tr('终点高程均值 {0}m').format(value)})"

    @property
    def nbytes(self):
        return self.z.nbytes + (self.status.nbytes if self.status is not None else 0)


class HistoryPanel(QWidget):
    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self.mw = main_window
        self.snapshots: list[RunSnapshot] = []
        self._next_number = 1
        self._online_info = self._online_key = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        hint = QLabel(tr("按住 Ctrl 选两次运行，比较高程变化。"))
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {style.TEXT_MUTED}; padding: 4px 2px;")
        lay.addWidget(hint)
        self.listw = QListWidget()
        self.listw.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.listw.setToolTip(tr("每次运行结束自动记录；选中两条可A/B对比，选中一条可回滚"))
        lay.addWidget(self.listw)
        btns = QHBoxLayout()
        b_cmp = QPushButton(tr("A/B 对比"))
        b_cmp.clicked.connect(self.compare_selected)
        lay.addWidget(b_cmp)
        b_rb = QPushButton(tr("回滚到此快照"))
        b_rb.clicked.connect(self.rollback_selected)
        b_del = QPushButton(tr("删除"))
        b_del.clicked.connect(self.delete_selected)
        for b in (b_rb, b_del):
            btns.addWidget(b)
        lay.addLayout(btns)

    # ------------------------------------------------ 记录
    def add_snapshot(self, name, z, grid_info, wf, history):
        ws = getattr(self.mw, "ws", None)
        if getattr(ws, "grid_info", None) is not grid_info:
            ws = None  # e.g. snapshots supplied by an external workflow
        if grid_info and grid_info.get("type") == "RasterModelGrid(在线DEM)":
            if self._online_info is not grid_info:
                self._online_info, self._online_key = grid_info, object()
        snap = RunSnapshot(name, z, grid_info, wf, history, ws=ws,
                           number=self._next_number, online_key=self._online_key)
        self._next_number += 1
        self.snapshots.append(snap)
        # Keep the most recent pair available even for unusually large rasters.
        while len(self.snapshots) > 2 and (len(self.snapshots) > RunSnapshot.MAX
                or sum(item.nbytes for item in self.snapshots) > 160_000_000):
            self.snapshots.pop(0)
        self.refresh()

    def refresh(self):
        self.listw.clear()
        for s in reversed(self.snapshots):              # 最新在上
            item = QListWidgetItem(s.label)
            item.setData(Qt.UserRole, s)
            item.setToolTip(s.label)
            self.listw.addItem(item)

    def _selected(self) -> list:
        return [it.data(Qt.UserRole) for it in self.listw.selectedItems()]

    # ------------------------------------------------ A/B 对比
    def compare_selected(self):
        sel = self._selected()
        if len(sel) != 2:
            QMessageBox.information(self, tr("A/B 对比"), tr("请按住 Ctrl 选中恰好两条快照"))
            return
        a, b = sorted(sel, key=lambda s: s.number)
        dlg = CompareDialog(a, b, self)
        try:
            dlg.exec()
        finally:
            dlg.deleteLater()

    # ------------------------------------------------ 回滚
    def rollback_selected(self):
        sel = self._selected()
        if len(sel) != 1:
            QMessageBox.information(self, tr("回滚到此快照"), tr("请选中一条快照"))
            return
        if self.mw._busy():
            QMessageBox.warning(self.mw, tr("忙碌"), tr("有任务正在后台运行，请等待完成或停止"))
            return
        snap = sel[0]
        mw = self.mw
        if not snap.wf.get("grid"):
            QMessageBox.warning(self, tr("无法回滚"),
                                tr("该快照没有网格配置（交互建的网格），无法重建。\n"
                                   "提示：载入预设运行后即可回滚。"))
            return
        try:
            from ..core.engine import Engine
            from ..core.workspace import Workspace
            # Stage the rebuild first; a deleted DEM must not erase the active run.
            staged = Workspace()
            staged.log_fn = mw.log
            eng = Engine(staged, mw.registry.plugins, log=mw.log)
            eng._build_grid(snap.wf["grid"])
            grid = staged.grid
            if grid.number_of_nodes != snap.z.size:
                raise ValueError(tr("原始网格已改变，无法安全恢复快照。"))
            if snap.layout is not None:
                rebuilt = RasterLayout.capture(snap.grid_info, snap.z.size, grid,
                                               snap.layout.source[-1])
                if rebuilt != snap.layout:
                    raise ValueError(tr("原始网格已改变，无法安全恢复快照。"))
            if snap.status is not None:
                grid.status_at_node[:] = snap.status
            elif snap.wf.get("boundary"):
                eng._apply_boundary(snap.wf["boundary"])
            staged.at_node["topographic__elevation"] = np.array(snap.z, dtype=float, copy=True)
            mw.ws.set_grid(grid, deepcopy(snap.grid_info))
            if snap.layout and snap.grid_info.get("type") == "RasterModelGrid(在线DEM)":
                self._online_info, self._online_key = mw.ws.grid_info, snap.layout.source[-1]
            mw.ws.history = list(snap.history)
            mw.ws.steps_done = snap.steps_done
            mw.ws.interrupted = snap.interrupted
            mw.ws.components.clear()
            mw.ws.completed_name = None
            mw.ws.dt = float(snap.wf.get("time", {}).get("dt", 1.0))
            mw._frames_clear()
            mw.canvas.update_all(mw.ws)
            # Otherwise the next Run immediately rebuilds the original terrain.
            restored = deepcopy(snap.wf)
            restored["grid_rebuild"] = False
            mw.workflow_panel.load_workflow(restored)
            mw._update_status_pills()
            if mw.lab_panel is not None:
                mw.lab_panel.refresh()
            mw.log(tr("已回滚到快照: {0}（可继续点运行演化）").format(snap.label))
            QMessageBox.information(mw, tr("回滚成功"),
                                    tr("已恢复该时刻的地形。\n注意：组件内部状态会重新实例化，直接点运行即可继续演化。"))
        except Exception as e:
            QMessageBox.critical(mw, tr("回滚失败"), str(e))

    def delete_selected(self):
        sel = self._selected()
        for s in sel:
            if s in self.snapshots:
                self.snapshots.remove(s)
        self.refresh()


class CompareDialog(QDialog):
    """Inspect two runs, then export node-level results without blocking the UI."""

    def __init__(self, a: RunSnapshot, b: RunSnapshot, parent=None):
        super().__init__(parent)
        self.a, self.b = a, b
        self.setWindowTitle(tr("A/B 高程变化分析"))
        screen = self.screen().availableGeometry()
        self.resize(min(1080, screen.width() - 40), min(610, screen.height() - 60))
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 14, 18, 14)
        root.setSpacing(10)
        header = QHBoxLayout()
        self.runs = QLabel()
        self.runs.setTextFormat(Qt.PlainText)
        self.runs.setWordWrap(True)
        self.runs.setStyleSheet(f"color: {style.TEXT}; font-weight: 600; font-size: 14px;")
        header.addWidget(self.runs, 1)
        self.swap_button = QPushButton(tr("交换 A / B"))
        self.swap_button.clicked.connect(self.swap)
        header.addWidget(self.swap_button)
        root.addLayout(header)

        self.figure = Figure(facecolor=style.BG_PANEL, layout="compressed")
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumHeight(170)
        root.addWidget(self.canvas, 1)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet(f"color: {style.ACCENT_LIGHT}; font-size: 14px; font-weight: 600;")
        root.addWidget(self.summary)
        stats = QHBoxLayout()
        stats.addWidget(QLabel(tr("分类阈值 ±")))
        self.threshold = QDoubleSpinBox()
        self.threshold.setDecimals(5)
        self.threshold.setRange(0.0, 1e6)
        self.threshold.setSingleStep(.01)
        self.threshold.setSuffix(" m")
        self.threshold.setKeyboardTracking(False)
        self.threshold.valueChanged.connect(self._update_counts)
        stats.addWidget(self.threshold)
        self.counts = QLabel()
        self.counts.setWordWrap(True)
        stats.addSpacing(10)
        stats.addWidget(self.counts, 1)
        root.addLayout(stats)

        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.PlainText)
        self.note.setStyleSheet(f"color: {style.TEXT_MUTED}; font-size: 12px;")
        root.addWidget(self.note)
        footer = QHBoxLayout()
        self.save_button = QPushButton(tr("导出逐点 CSV…"))
        self.save_button.clicked.connect(self._export)
        self.save_button.setToolTip(tr("仅导出配对节点。行列从 0 开始，原点在左下；坐标沿用网格单位。"))
        self.close_button = QPushButton(tr("关闭"))
        self.close_button.clicked.connect(self.reject)
        # Enter confirms a typed tolerance; it must never silently swap A and B.
        for button in (self.swap_button, self.save_button, self.close_button):
            button.setAutoDefault(False)
        footer.addWidget(self.save_button)
        footer.addStretch()
        footer.addWidget(self.close_button)
        root.addLayout(footer)
        self._file = self._chunks = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._write_chunk)
        self._render()

    def swap(self):
        self.a, self.b = self.b, self.a
        self._render()

    def _render(self):
        a, b = self.a, self.b
        self.runs.setText(f"A   #{a.number}   {a.name[:36]}   ·   {a.time:%H:%M:%S}\n"
                          f"B   #{b.number}   {b.name[:36]}   ·   {b.time:%H:%M:%S}")
        self.runs.setToolTip(a.label + "\n" + b.label)
        self.change = change = Change.between(a, b)
        self.save_button.setEnabled(change is not None)
        self.threshold.setEnabled(change is not None)
        self.figure.clear()

        fields = []
        for snap in (a, b):
            z = np.ma.masked_invalid(snap.z, copy=False)
            missing = snap.grid_info.get("params", {}).get("nodata_value")
            if missing is not None:
                z = np.ma.masked_equal(z, missing, copy=False)
            fields.append(z)
        valid = [z for z in fields if z.count()]
        lo = min((float(z.min()) for z in valid), default=0)
        hi = max((float(z.max()) for z in valid), default=1)
        if lo == hi:
            lo, hi = lo - .5, hi + .5
        n = 3 if change else 2
        for i, (snap, field) in enumerate(zip((a, b), fields)):
            ax = self.figure.add_subplot(1, n, i + 1)
            self._map(ax, snap.layout, field, "AB"[i] + " (m)", "terrain", lo, hi)
        if change is not None:
            lim = max(abs(change.minimum), abs(change.maximum)) or 1.0
            self._map(self.figure.add_subplot(1, 3, 3), change.layout, change.delta,
                      "B − A (m)", "RdBu_r", -lim, lim)
            self.summary.setText(tr("配对节点 {0} / {1}    ·    平均差 {2} m    ·    差值范围 {3} 至 {4} m").format(
                f"{change.count:,}", f"{a.z.size:,}", f"{change.mean:+.5g}",
                f"{change.minimum:+.5g}", f"{change.maximum:+.5g}"))
            self._update_counts()
            self.note.setText(tr("A、B 共用色标。B−A 蓝降红升，不代表成因。统计含边界，阈值仅影响分类。"))
        else:
            self.counts.clear()
            self.summary.setText(tr("无法逐点比较：网格或来源不匹配，或无共同有效节点。"))
            self.note.setText(tr("请选择同一来源、行列数、间距和原点一致的规则栅格。在线 DEM 仅比较同一次下载。"))
        self.canvas.draw_idle()

    def _map(self, ax, layout, z, title, cmap, lo, hi):
        ax.set_title(title, color=style.TEXT, fontsize=11, weight="bold")
        ax.set_facecolor(style.BG_INPUT)
        ax.set_xticks([])
        ax.set_yticks([])
        if layout is None or not np.isfinite(z).any():
            ax.text(.5, .5, "—", color=style.TEXT_MUTED, ha="center", va="center")
            return
        image = ax.imshow(z.reshape(layout.shape), origin="lower", extent=layout.extent,
                          cmap=cmap, interpolation="nearest", vmin=lo, vmax=hi)
        bar = self.figure.colorbar(image, ax=ax, shrink=.85, orientation="horizontal", pad=.06)
        bar.ax.tick_params(labelsize=9, colors=style.TEXT_MUTED)
        bar.ax.xaxis.get_offset_text().set_color(style.TEXT_MUTED)

    def _update_counts(self):
        if self.change is not None:
            up, down, within = self.change.counts(self.threshold.value())
            self.counts.setText(tr("上升 {0}    ·    下降 {1}    ·    阈值内 {2}").format(
                f"{up:,}", f"{down:,}", f"{within:,}"))

    def _export(self):
        name = f"Landlab_A{self.a.number}_B{self.b.number}.csv"
        path, _ = QFileDialog.getSaveFileName(self, tr("导出逐点 CSV…"), name, "CSV (*.csv)")
        if not path:
            return
        self._file = QSaveFile(path)
        if not self._file.open(QIODevice.WriteOnly):
            self.note.setText(tr("保存失败") + ": " + self._file.errorString())
            self._file = None
            return
        self._chunks = self.change.csv_chunks(self.threshold.value(), self.a.number, self.b.number)
        self._set_exporting(True)
        self.note.setText(tr("正在写入 CSV，关闭窗口可取消。"))
        self._timer.start(1)

    def _set_exporting(self, active):
        for widget in (self.threshold, self.save_button, self.swap_button):
            widget.setEnabled(not active)
        self.close_button.setText(tr("取消") if active else tr("关闭"))

    def _write_chunk(self):
        try:
            chunk = next(self._chunks, None)
            if chunk is None:
                if not self._file.commit():
                    raise OSError(self._file.errorString())
                self.note.setText(tr("已保存") + ": " + self._file.fileName())
                self._finish_export()
            elif self._file.write(chunk) != len(chunk):
                raise OSError(self._file.errorString())
        except Exception as exc:
            self.note.setText(tr("保存失败") + ": " + str(exc))
            self._finish_export()

    def _finish_export(self):
        self._timer.stop()
        if self._file is not None and self._file.isOpen():
            self._file.cancelWriting()
        self._file = self._chunks = None
        self._set_exporting(False)

    def reject(self):
        if self._file is not None:
            self._finish_export()
        super().reject()

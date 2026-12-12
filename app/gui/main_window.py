"""
主窗口：左侧[组件库/预设/运行历史] | 中间[工作流+代码编辑] | 右侧[六视图画布] | 底部控制台。
线程模型：模拟/导出/扫描/动画均在 QThread 中跑，绘图只在主线程。
"""

from __future__ import annotations

import json
import os
import traceback

import numpy as np
from PySide6.QtCore import QProcess, QSettings, QSize, Qt, QThread, QTimer, QUrl, Slot
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QDockWidget, QFileDialog, QFrame, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow,
                               QMessageBox, QProgressBar, QScrollArea, QSizePolicy,
                               QSplitter, QStackedWidget, QToolBar,
                               QTabWidget, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from ..core.engine import Engine
from ..core.plugin_loader import app_root as _app_root, plugins_dir
from ..core.registry import Registry
from ..core.workspace import Workspace
from ..workers.sim_worker import AnimWorker, FuncWorker, SimWorker, StopFlag
from .canvas_panel import CanvasPanel
from .code_editor import CodeEditorPanel
from .console import ConsolePanel
from .export_dialog import ExportDialog
from .grid_dialog import GridDialog
from .history_panel import HistoryPanel
from .workflow_panel import WorkflowPanel
from .terrain_design import TerrainStart, terrain_icon
from ..core.i18n import tr, tr_cat

APP_ROOT = _app_root()
PRESET_DIR = os.path.join(APP_ROOT, "presets")
ORG, APP_NAME = "LandlabGUI", "main"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        # 先定语言再建界面：窗口标题等一次性文本也要用对语言
        # （原先 setWindowTitle 在 set_lang 之前，英文模式下标题永远是中文）
        self.settings = QSettings(ORG, APP_NAME)
        from ..core import i18n
        i18n.set_lang(str(self.settings.value("lang", "zh") or "zh"))
        self.setWindowTitle(tr("Landlab 地貌模拟工作台"))
        self.setWindowIcon(terrain_icon("ridge"))
        self.resize(1500, 900)

        # ---- 核心对象 ----
        self.ws = Workspace()
        self._boot_queue: list[str] = []
        # 有缓存就直接用；没有缓存也不在这里重扫，窗口先出来。
        self.registry = Registry(APP_ROOT, log=self._boot_log, defer_component_scan=True)
        self.worker: SimWorker | None = None
        self.func_worker: FuncWorker | None = None
        self.anim_worker: AnimWorker | None = None
        self.sweep_worker = None
        self._frames: list = []           # 动画帧 [(z2d, vmin, vmax, title)]
        self._frame_vlims = [None, None]  # 全程稳定的色标范围
        self._frame_bytes = 0             # 帧内存占用（float32 字节数）
        self.recent_files: list[str] = []
        self._closing = False
        self._update_worker = None
        self._update_interactive = False
        self._close_after_update = False
        self.lab_dock = None
        self.lab_panel = None

        # ---- 面板 ----
        self.console = ConsolePanel()
        self.canvas = CanvasPanel()
        self.canvas.set_frames_provider(lambda: self._frames)
        self.workflow_panel = WorkflowPanel(self.ws, self.registry, on_changed=self._update_status_pills)
        self.editor = CodeEditorPanel(self.ws, self.registry,
                                      on_snapshot=self._on_snapshot, log=self.log)
        self.editor.busy_check = self._busy
        self.history_panel = HistoryPanel(self)
        # 工作流面板顶部的大运行/停止按钮
        self.workflow_panel.btn_run_big.clicked.connect(self.run_workflow)
        self.workflow_panel.btn_stop_big.clicked.connect(self.stop_workflow)

        self._build_left_panel()
        self._build_layout()
        self._build_actions()
        self._restore_settings()
        self._update_status_pills()

        self.ws.log_fn = self.log
        for m in self._boot_queue:
            self.console.log(m)
        self._boot_queue.clear()
        self.log(tr("Landlab 地貌模拟工作台已启动（深色主题）"))
        if self.registry.components_ready:
            self.log(tr("组件库: {0} 个 landlab 组件, {1} 个自定义插件").format(
                len(self.registry.schemas), len(self.registry.plugins)))
        self.log(tr("课堂实验: 打开帮助菜单里的「课堂实验」，用一节课走完河流下切；想自己探索可看「新手引导」。"))

        # 走完课堂实验或明确跳过之后才记 classroom_seen。旧的 wizard_seen
        # 只说明看过原来的引导，避免测试和老用户每次启动都被拦住。
        if (not self.settings.value("classroom_seen", False, bool)
                and not self.settings.value("wizard_seen", False, bool)):
            QTimer.singleShot(0, self, self.open_classroom_lab)

        # 启动 3 秒后静默检查更新（仅在存在新版本时友好提醒）
        QTimer.singleShot(3000, self, self._check_on_startup)
        self._fit_window_to_screen()
        if not self.registry.components_ready:
            self._start_component_scan()

    # ================================================== 日志
    def _boot_log(self, msg: str):
        if hasattr(self, "console"):
            self.console.log(str(msg))
        else:
            self._boot_queue.append(str(msg))

    def log(self, msg: str):
        self.console.log(msg)

    # ================================================== 左侧面板（三标签）
    def _build_left_panel(self):
        self.library_tabs = tabs = QTabWidget()
        tabs.setDocumentMode(True)

        # -- 组件库 --
        w1 = QWidget()
        v1 = QVBoxLayout(w1)
        v1.setContentsMargins(4, 4, 4, 4)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("搜索组件、插件或算法..."))
        self.search.setAccessibleName(tr("搜索组件"))
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip(tr("输入组件名，按下方向键选择，回车添加") + "  ·  Ctrl+K")
        self.search.textChanged.connect(self._filter_tree)
        QShortcut(QKeySequence(Qt.Key_Down), self.search, self._select_first_match,
                  context=Qt.WidgetShortcut)
        v1.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabel(tr("组件库（双击添加到工作流）"))
        self.tree.setAccessibleName(tr("组件库"))
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(13)
        self.tree.itemActivated.connect(self._on_tree_double)
        v1.addWidget(self.tree)
        tabs.addTab(w1, tr("组件库"))
        self._fill_tree("")

        # -- 场景预设 --
        w2 = QWidget()
        v2 = QVBoxLayout(w2)
        v2.setContentsMargins(4, 4, 4, 4)
        tip = QLabel(tr("双击载入预设，点运行即跑（自动建网格）"))
        tip.setWordWrap(True)
        v2.addWidget(tip)
        self.preset_list = QListWidget()
        self.preset_list.setAccessibleName(tr("场景预设"))
        self.preset_list.itemActivated.connect(self._load_preset)
        v2.addWidget(self.preset_list)
        tabs.addTab(w2, tr("场景预设"))
        self._load_preset_files()

        # -- 运行历史 --
        tabs.addTab(self.history_panel, tr("运行历史"))

        dock = QDockWidget(tr("组件与预设"), self)
        dock.setObjectName("components_dock")
        dock.setWidget(tabs)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetClosable)
        dock.setMinimumWidth(200)
        self.components_dock = dock
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)

    def _fill_tree(self, filter_text: str):
        from ..core import i18n
        self.tree.clear()
        f = (filter_text or "").strip().lower()
        for cat in self.registry.categories():
            entries = self.registry.entries_in(cat)
            if f:
                entries = [e for e in entries
                           if f in e.name.lower() or f in (e.doc or "").lower()
                           or f in i18n.display_name(e.name).lower()]
            if not entries:
                continue
            cat_item = QTreeWidgetItem([f"{tr_cat(cat)} ({len(entries)})"])
            font = cat_item.font(0)
            font.setBold(True)
            cat_item.setFont(0, font)
            for e in entries:
                prefix = f"[{tr('插件')}] " if e.kind == "plugin" else ""
                it = QTreeWidgetItem([prefix + i18n.display_name(e.name)])
                it.setData(0, Qt.UserRole, e.name)
                tip = i18n.doc(e.name, e.doc or "")
                if i18n.is_zh():
                    tip = f"英文原名: {e.name}\n\n{tip}" if tip else f"英文原名: {e.name}"
                it.setToolTip(0, tip[:600] if tip else "")
                cat_item.addChild(it)
            self.tree.addTopLevelItem(cat_item)
        self.tree.expandAll()

    def _filter_tree(self, text):
        self._fill_tree(text)

    def _select_first_match(self):
        if self.tree.topLevelItemCount():
            group = self.tree.topLevelItem(0)
            group.setExpanded(True)
            self.tree.setCurrentItem(group.child(0))
            self.tree.setFocus()

    def _load_preset_files(self):
        self.presets = {}
        os.makedirs(PRESET_DIR, exist_ok=True)
        for fn in sorted(os.listdir(PRESET_DIR)):
            if not fn.endswith(".json"):
                continue
            path = os.path.join(PRESET_DIR, fn)
            try:
                with open(path, "r", encoding="utf-8") as fp:
                    wf = json.load(fp)
                name = wf.get("name", fn[:-5])
                self.presets[name] = wf
                item = QListWidgetItem(name)
                item.setToolTip(wf.get("doc", ""))
                self.preset_list.addItem(item)
            except Exception as e:
                self._boot_log(f"预设加载失败 {fn}: {e}")

    # ================================================== 布局/动作
    def _build_layout(self):
        # Let small screens scroll instead of compressing controls until values disappear.
        self.center_tabs = QTabWidget()
        self.workflow_scroll = QScrollArea()
        self.workflow_scroll.setWidgetResizable(True)
        self.workflow_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.workflow_scroll.setWidget(self.workflow_panel)
        self.center_tabs.addTab(self.workflow_scroll, tr("工作流"))
        self.center_tabs.addTab(self.editor, tr("代码编辑器"))
        self.center_tabs.setMinimumSize(180, 140)

        self.plot_stack = QStackedWidget()
        self.start_surface = TerrainStart(lambda: self._show_library(1), self.new_grid,
                                          self._show_plots)
        self.plot_stack.addWidget(self.start_surface)
        self.plot_stack.addWidget(self.canvas)
        self.plot_stack.setMinimumSize(185, 160)
        self.canvas.setMinimumSize(180, 160)
        if hasattr(self.canvas, "view_ready"):
            self.canvas.view_ready.connect(self._show_plots)
        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(6)
        splitter.addWidget(self.center_tabs)
        splitter.addWidget(self.plot_stack)
        splitter.setSizes([640, 710])
        self.setCentralWidget(splitter)

        dock = QDockWidget(tr("控制台"), self)
        dock.setObjectName("console_dock")
        dock.setWidget(self.console)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable
                         | QDockWidget.DockWidgetClosable)
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)
        dock.setMinimumHeight(104)
        self.console_dock = dock
        self._focus_hidden = []
        self._focus_top = None

    def _build_actions(self):
        # ---- 网格菜单 ----
        m_grid = self.menuBar().addMenu(tr("网格(&G)"))
        act_new = QAction(tr("新建网格 / 导入DEM..."), self)
        act_new.triggered.connect(self.new_grid)
        m_grid.addAction(act_new)
        act_dem = QAction(tr("从在线地图下载真实DEM..."), self)
        act_dem.setToolTip(tr("按地名或经纬度范围下载全球真实地形（SRTM/Copernicus，免密钥）"))
        act_dem.triggered.connect(self.download_dem_dialog)
        m_grid.addAction(act_dem)
        act_dem_dir = QAction(tr("打开DEM下载文件夹"), self)
        act_dem_dir.setToolTip(tr("查看已下载保存的 DEM 文件（.asc，可直接再导入）"))
        act_dem_dir.triggered.connect(self.open_dem_dir)
        m_grid.addAction(act_dem_dir)
        act_export = QAction(tr("导出当前地形..."), self)
        act_export.triggered.connect(self.export_current)
        m_grid.addAction(act_export)
        act_info = QAction(tr("网格信息"), self)
        act_info.triggered.connect(self.show_grid_info)
        m_grid.addAction(act_info)

        # ---- 文件菜单 ----
        m_file = self.menuBar().addMenu(tr("文件(&F)"))
        act_open = QAction(tr("打开工作流..."), self)
        act_open.triggered.connect(self.open_workflow)
        act_save = QAction(tr("保存工作流..."), self)
        act_save.triggered.connect(self.save_workflow)
        act_open.setShortcut(QKeySequence.StandardKey.Open)
        act_save.setShortcut(QKeySequence.StandardKey.Save)
        m_file.addAction(act_open)
        m_file.addAction(act_save)
        self.m_recent = m_file.addMenu(tr("最近打开"))
        self._rebuild_recent_menu()

        # ---- 运行菜单 ----
        m_run = self.menuBar().addMenu(tr("运行(&R)"))
        self.act_start = QAction(tr("运行工作流 (F5)"), self)
        self.act_start.setShortcut(QKeySequence("F5"))
        self.act_start.triggered.connect(self.run_workflow)
        self.act_stop = QAction(tr("停止模拟"), self)
        self.act_stop.setEnabled(False)
        self.act_stop.triggered.connect(self.stop_workflow)
        m_run.addAction(self.act_start)
        m_run.addAction(self.act_stop)

        # ---- 工具菜单 ----
        m_tools = self.menuBar().addMenu(tr("工具(&T)"))
        act_ai = QAction(tr("AI 参数助手..."), self)
        act_ai.setToolTip(tr("自然语言描述场景，AI 自动配置工作流"))
        act_ai.triggered.connect(self.open_ai_assistant)
        m_tools.addAction(act_ai)
        m_tools.addSeparator()
        act_sweep = QAction(tr("参数扫描批量实验..."), self)
        act_sweep.triggered.connect(self.open_sweep)
        m_tools.addAction(act_sweep)
        act_report = QAction(tr("生成实验报告..."), self)
        act_report.triggered.connect(self.generate_report)
        m_tools.addAction(act_report)
        self.act_anim = QAction(tr("导出演化动画..."), self)
        self.act_anim.setEnabled(False)
        self.act_anim.triggered.connect(self.export_animation)
        m_tools.addAction(self.act_anim)
        m_tools.addSeparator()
        m_tools.addAction(act_export)

        # ---- 插件菜单 ----
        m_plug = self.menuBar().addMenu(tr("插件(&P)"))
        act_reload = QAction(tr("重载插件"), self)
        act_reload.triggered.connect(self.reload_plugins)
        act_dir = QAction(tr("打开插件文件夹"), self)
        act_dir.triggered.connect(self.open_plugin_dir)
        m_plug.addAction(act_reload)
        m_plug.addAction(act_dir)

        # ---- View and keyboard navigation ----
        menu = self.menuBar().addMenu(tr("视图(&V)"))
        self.act_focus = menu.addAction(tr("专注画布"))
        self.act_focus.setCheckable(True)
        self.act_focus.setShortcut(QKeySequence("F11"))
        self.act_focus.setToolTip(tr("展开画布，暂时收起工作流和停靠面板；再按 F11 恢复"))
        self.act_focus.toggled.connect(self._focus_plots)
        menu.addSeparator()
        self.act_search = menu.addAction(tr("搜索组件"))
        self.act_search.setShortcut(QKeySequence("Ctrl+K"))
        self.act_search.triggered.connect(lambda: self._show_library(0))
        self.library_actions = []
        for index in range(self.library_tabs.count()):
            action = menu.addAction(self.library_tabs.tabText(index))
            action.setShortcut(QKeySequence(f"Ctrl+{index + 1}"))
            action.triggered.connect(lambda checked=False, i=index: self._show_library(i))
            self.library_actions.append(action)
        menu.addSeparator()
        menu.addAction(self.components_dock.toggleViewAction())
        console = self.console_dock.toggleViewAction()
        console.setShortcut(QKeySequence("Ctrl+L"))
        menu.addAction(console)

        # ---- 帮助菜单 ----
        m_help = self.menuBar().addMenu(tr("帮助(&H)"))
        act_lab = QAction(tr("课堂实验"), self)
        act_lab.triggered.connect(self.open_classroom_lab)
        m_help.addAction(act_lab)
        act_wiz = QAction(tr("新手引导"), self)
        act_wiz.triggered.connect(lambda: self._show_wizard())
        m_help.addAction(act_wiz)
        act_doc = QAction(tr("插件开发指南"), self)
        act_doc.triggered.connect(self._open_plugin_doc)
        m_help.addAction(act_doc)
        m_help.addSeparator()
        act_update = QAction(tr("检查更新..."), self)
        act_update.triggered.connect(lambda: self.check_for_updates(interactive=True))
        m_help.addAction(act_update)
        m_help.addSeparator()
        act_about = QAction(tr("关于"), self)
        from ..core.version import __version__
        act_about.triggered.connect(lambda: QMessageBox.about(
            self, tr("关于"),
            f"<b>Landlab Geomorphology Workbench</b> v{__version__}<br>" + tr("Landlab 地貌模拟工作台") +
            "<br>" + tr("主要给上课的学生和大学老师：帮助菜单里的课堂实验是一节河流下切课。") +
            "<br><br>" + (tr("组件库: {0} 个 landlab 组件, {1} 个自定义插件").format(
                len(self.registry.schemas), len(self.registry.plugins))
                if self.registry.components_ready else tr("正在读取组件库...")) +
            "<br>PySide6 · Landlab 2.x<br><br>"
            "<a href='https://github.com/lifensame/LandlabGUI'>https://github.com/lifensame/LandlabGUI</a>"))
        m_help.addAction(act_about)

        # ---- 语言切换（组件名/说明 中文 <-> English）----
        m_lang = m_help.addMenu(tr("组件显示语言 / Language"))
        from ..core import i18n
        self.act_lang_zh = QAction(tr("中文（组件中文名+中文说明）"), self, checkable=True)
        self.act_lang_en = QAction("English (original names & docs)", self, checkable=True)
        self.act_lang_zh.triggered.connect(lambda: self.switch_language("zh"))
        self.act_lang_en.triggered.connect(lambda: self.switch_language("en"))
        grp_actions = (self.act_lang_zh, self.act_lang_en)
        for a in grp_actions:
            m_lang.addAction(a)
        self._sync_lang_actions()

        bar = QToolBar(tr("工作台工具栏"), self)
        bar.setObjectName("terrainToolbar")
        bar.setMovable(False)
        bar.setIconSize(QSize(18, 18))
        bar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.addToolBar(bar)
        menu.addAction(bar.toggleViewAction())
        mark = QLabel()
        mark.setPixmap(self.windowIcon().pixmap(26, 26))
        bar.addWidget(mark)
        title = QLabel("Landlab")
        title.setObjectName("workbenchName")
        bar.addWidget(title)
        bar.addSeparator()
        for action, symbol, label in [
            (act_new, "grid", tr("新建网格")),
            (act_dem, "globe", tr("在线地形")),
            (self.library_actions[1], "presets", tr("场景预设")),
            (self.library_actions[2], "history", tr("运行历史")),
            (act_lab, "lab", tr("课堂实验")),
            (console, "terminal", tr("控制台")),
            (self.act_focus, "focus", tr("专注画布")),
        ]:
            action.setIcon(terrain_icon(symbol))
            action.setIconText(label)
            bar.addAction(action)

        sb = self.statusBar()
        self.status_label = QLabel(tr("就绪").strip() + "   /   F5  " + tr("运行工作流"))
        self.status_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        sb.addWidget(self.status_label, 1)
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(190)
        self.progress.hide()
        sb.addPermanentWidget(self.progress)
        self.pill_grid = QLabel(tr("网格: 未初始化"))
        self.pill_steps = QLabel(tr("步骤: 0 步"))
        self.pill_frames = QLabel(tr("动画帧: 0"))
        for label in (self.pill_grid, self.pill_steps, self.pill_frames):
            label.setProperty("metric", True)
            sb.addPermanentWidget(label)

        # 快照节流：模拟高频快照信号合并到 ≥300ms 一次绘制，
        # 防止刷新淹没主线程（界面卡顿根源）
        self._pending_z = None
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(300)
        self._refresh_timer.timeout.connect(self._do_canvas_refresh)

    def _show_library(self, index):
        self.act_focus.setChecked(False)
        self.components_dock.show()
        self.components_dock.raise_()
        self.library_tabs.setCurrentIndex(index)
        if index == 0:
            self.search.setFocus()
            self.search.selectAll()
        elif index == 1:
            self.preset_list.setFocus()
        else:
            self.history_panel.listw.setFocus()

    def _show_plots(self):
        self.plot_stack.setCurrentWidget(self.canvas)

    def _focus_plots(self, enabled):
        # Remember hidden panels separately: do not reopen anything the user closed.
        if enabled:
            self._focus_hidden = [widget for widget in (self.center_tabs, self.components_dock,
                                  self.console_dock, self.lab_dock)
                                  if widget is not None and not widget.isHidden()]
            self._focus_top = next((dock for dock in (self.lab_dock, self.components_dock)
                                    if dock is not None and not dock.visibleRegion().isEmpty()), None)
            for widget in self._focus_hidden:
                widget.hide()
            self.plot_stack.setFocus()
        else:
            for widget in self._focus_hidden:
                widget.show()
            self._focus_hidden.clear()
            if self._focus_top is not None:
                self._focus_top.raise_()

    # ================================================== 设置记忆
    def _restore_settings(self):
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        state = self.settings.value("windowState")
        if state is not None and self.settings.value("winstate_ver", 0, int) == 4:
            self.restoreState(state)
        else:
            self.resizeDocks([self.console_dock], [134], Qt.Vertical)
            self.settings.setValue("winstate_ver", 4)
        rf = self.settings.value("recent_files", []) or []
        if isinstance(rf, str):          # QSettings 单条目时可能返回纯字符串
            rf = [rf]
        self.recent_files = [str(p) for p in rf if p]
        self._rebuild_recent_menu()

    def closeEvent(self, ev):
        self._closing = True
        scan = getattr(self, "_scan_worker", None)
        if scan is not None and scan.isRunning():
            scan.wait(5000)
        workers = [self.worker, self.func_worker, self.anim_worker,
                   getattr(self, "sweep_worker", None), self.editor.worker]
        if any(w is not None and w.isRunning() for w in workers):
            r = QMessageBox.question(self, tr("正在运行"), tr("有任务仍在后台运行，确定退出？"),
                                     QMessageBox.Yes | QMessageBox.No)
            if r != QMessageBox.Yes:
                self._closing = False
                ev.ignore()
                return
            for w in workers:
                if w is not None and w.isRunning() and hasattr(w, "stop"):
                    w.stop()
            for w in workers:
                if w is not None:
                    w.wait(5000)
        if any(w is not None and w.isRunning() for w in [scan, *workers]):
            # 超时后不可销毁还在运行的 QThread，保留窗口供稍后重试。
            self._closing = False
            ev.ignore()
            self.log(tr("后台任务尚未结束，请稍后再关闭窗口。"))
            return
        if self._update_worker is not None and self._update_worker.isRunning():
            # The read-only network check has a short timeout. Let it finish
            # asynchronously so we don't destroy a running QThread on close.
            self._close_after_update = True
            ev.ignore()
            return
        self.act_focus.setChecked(False)
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("windowState", self.saveState())
        self.settings.setValue("winstate_ver", 4)
        self.settings.setValue("recent_files", self.recent_files)
        super().closeEvent(ev)

    # ================================================== 最近文件
    def _rebuild_recent_menu(self):
        self.m_recent.clear()
        self.m_recent.setEnabled(bool(self.recent_files))
        for p in self.recent_files[:8]:
            act = QAction(os.path.basename(p), self)
            act.setToolTip(p)
            act.triggered.connect(lambda _=False, path=p: self._open_workflow_path(path))
            self.m_recent.addAction(act)

    def _add_recent(self, path: str):
        if path in self.recent_files:
            self.recent_files.remove(path)
        self.recent_files.insert(0, path)
        self.recent_files = self.recent_files[:8]
        self._rebuild_recent_menu()

    # ================================================== 网格
    def _on_tree_double(self, item, col):
        name = item.data(0, Qt.UserRole)
        if not name:
            return
        entry = self.registry.get(name)
        if entry:
            self.workflow_panel.add_step(entry)

    def new_grid(self):
        if self._busy():
            QMessageBox.warning(self, tr("忙碌"), tr("有任务正在后台运行，请等待完成或停止"))
            return
        dlg = GridDialog(self)
        if not dlg.exec():
            return
        cfg = dlg.result_config()
        try:
            engine = Engine(self.ws, self.registry.plugins, log=self.log)
            if cfg["grid"].get("dem_file"):
                engine._load_dem(cfg["grid"]["dem_file"])
            else:
                engine._build_grid(cfg["grid"])
                if cfg.get("boundary"):
                    engine._apply_boundary(cfg["boundary"])
                if cfg.get("terrain"):
                    self.ws.init_terrain(**cfg["terrain"])
            self.canvas.update_all(self.ws)
            self._set_status(tr("网格 {0} 节点").format(self.ws.grid.number_of_nodes))
            self.workflow_panel.set_grid_config(cfg["grid"], cfg.get("terrain"),
                                                cfg.get("boundary"), from_dialog=True)
            self._frames_clear()
        except Exception as e:
            QMessageBox.critical(self, tr("建网格失败"), f"{type(e).__name__}: {e}")
            self.log(tr("运行出错") + ":\n" + traceback.format_exc())

    def show_grid_info(self):
        if not self.ws.has_grid:
            QMessageBox.information(self, tr("网格信息"), tr("尚无网格"))
            return
        g = self.ws.grid
        fields = ", ".join(list(g.at_node.keys())[:12])
        QMessageBox.information(
            self, "网格信息",
            f"类型: {self.ws.grid_info.get('type')}\n"
            f"节点数: {g.number_of_nodes}\n"
            f"字段: {fields}{' ...' if len(g.at_node) > 12 else ''}")

    # ================================================== 在线DEM
    def download_dem_dialog(self):
        if self._busy():
            QMessageBox.warning(self, tr("忙碌"), tr("有任务正在后台运行，请等待完成"))
            return
        from .dem_dialog import DemDownloadDialog
        dlg = DemDownloadDialog(self.settings, self)
        if not dlg.exec():
            return
        cfg = dlg.config()
        self._dem_cfg = cfg
        self._dem_result = None
        self.log(tr("开始下载在线DEM: {0} ...").format(cfg["name"][:60]))
        self.func_worker = FuncWorker(self._dem_download_and_build, cfg)
        self.func_worker.sig_log.connect(self.log)
        self.func_worker.sig_result.connect(self._dem_ready)
        self.func_worker.sig_done.connect(self._on_dem_done)
        self.func_worker.start()

    def _dem_download_and_build(self, cfg):
        """后台线程：下载瓦片 → 建网格 → 存盘。

        建网格（大区域实测 1.5 s）与写文件都留在后台，主线程只做显示，
        否则下载一结束界面会明显卡一下。
        """
        from ..core import dem_fetch
        z2d, dx, meta = dem_fetch.fetch_dem(cfg["south"], cfg["north"], cfg["west"],
                                            cfg["east"], cfg["zoom"], proxies=cfg["proxy"])
        from landlab import RasterModelGrid
        grid = RasterModelGrid(tuple(z2d.shape), xy_spacing=dx)
        grid.at_node["topographic__elevation"] = np.asarray(z2d, dtype=float).reshape(-1)
        try:
            path = dem_fetch.save_dem(grid, cfg.get("name") or "dem")
        except Exception as e:          # 存盘失败不应连累建网格
            path = None
            print(tr("DEM 存盘失败: {0}").format(e))
        return {"grid": grid, "dx": dx, "meta": meta,
                "shape": list(z2d.shape), "path": path}

    def _dem_ready(self, result):
        self._dem_result = result

    def _on_dem_done(self, ok, msg):
        res = getattr(self, "_dem_result", None)
        cfg = getattr(self, "_dem_cfg", {})
        self.func_worker = None
        if not ok or not res:
            QMessageBox.critical(self, tr("DEM下载失败"), msg)
            return
        try:
            grid, dx = res["grid"], res["dx"]
            shape = res["shape"]
            self.ws.set_grid(grid, {"type": "RasterModelGrid(在线DEM)",
                                    "params": {"分辨率": f"{dx:.1f} m",
                                               "区域": cfg.get("name", "")[:60],
                                               "shape": shape,
                                               "xy_spacing": dx}})
            Engine(self.ws, self.registry.plugins, log=self.log)._apply_boundary(
                cfg.get("boundary", "south_open"))
            self.canvas.update_all(self.ws)
            self.workflow_panel.set_grid_config(
                {"type": "RasterModelGrid", "params": {"shape": shape, "xy_spacing": dx}},
                None, cfg.get("boundary"), from_dialog=True)
            self._frames_clear()
            self._set_status(tr("真实DEM {0}×{1} 格").format(shape[0], shape[1]))
            if res.get("path"):
                self.log(tr("DEM 已保存: {0}").format(res["path"]))
            self.log(tr("真实地形已就绪！推荐工作流: 构造抬升(可选) → PriorityFloodFlowRouter "
                     "→ FastscapeEroder → LinearDiffuser，点 ▶ 运行即可模拟河流切割真实山脉"))
        except Exception as e:
            QMessageBox.critical(self, tr("建网格失败"), f"{type(e).__name__}: {e}")
            self.log(tr("运行出错") + ":\n" + traceback.format_exc())

    # ================================================== 运行
    def run_workflow(self):
        if self._busy():
            QMessageBox.warning(self, tr("忙碌"), tr("有任务正在后台运行，请等待或停止"))
            return
        if not self.registry.components_ready:
            QMessageBox.information(
                self, tr("请稍候"),
                tr("组件库正在后台扫描，请稍后再运行。"))
            return
        if not self.workflow_panel.rebuild_check.isChecked() and not self.ws.has_grid:
            QMessageBox.warning(self, tr("缺少网格"),
                                tr("请先 菜单[网格]->新建网格，或载入预设（运行时自动建网格）"))
            return
        if not self.workflow_panel.steps:
            QMessageBox.warning(self, tr("空工作流"),
                                tr("请在左侧组件库双击组件/插件添加步骤，或载入场景预设"))
            return
        wf = self.workflow_panel.to_workflow()
        # 预校验：所有步骤引用的组件/插件必须存在（避免建完网格才在中途失败）
        missing = sorted({(st.get("component") or st.get("plugin"))
                          for st in wf["steps"]
                          if self.registry.get(st.get("component") or st.get("plugin")) is None})
        if missing:
            QMessageBox.critical(
                self, tr("运行失败"),
                tr("以下功能不存在（插件被删除/改名？）：\n{0}\n\n请删除或修正这些步骤后重试").format(
                    "\n".join(missing)))
            return

        # 步骤间依赖预检（DAG 校验）
        from ..core.engine import validate_workflow_dependencies
        dep_issues = validate_workflow_dependencies(wf, self.registry.schemas)
        if dep_issues:
            lines = [f"• 步骤 {it['step_index']} ({it['component']}): 缺少输入字段 '{it['missing_field']}'\n"
                     f"  建议前置添加: {it['suggestion']}" for it in dep_issues]
            msg = tr("检测到工作流可能缺少前置依赖字段：\n\n{0}\n\n若直接运行，引擎将自动用全零填充缺失字段，这可能导致模拟结果失真。\n是否继续运行？").format("\n".join(lines))
            btn = QMessageBox.warning(self, tr("依赖预检提示"), msg,
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if btn != QMessageBox.Yes:
                return

        self._frames_clear()
        self._current_wf = wf

        flag = StopFlag()
        engine = Engine(self.ws, self.registry.plugins, log=self._engine_log,
                        progress=self._engine_progress, snapshot=self._engine_snapshot,
                        stop_flag=flag)
        self.worker = SimWorker(engine, wf)
        self.worker.flag = flag
        self._last_progress_pct = -1
        self.worker.sig_log.connect(self.log)
        self.worker.sig_progress.connect(self._on_progress)
        self.worker.sig_snapshot.connect(self._on_snapshot)
        self.worker.sig_done.connect(self._on_done)
        self._set_running(True)
        self.worker.start()
        # 必须在 start() 之后：线程还没跑时 setPriority 只会警告，个别环境还会搅乱启动。
        try:
            self.worker.setPriority(QThread.Priority.LowPriority)
        except Exception:
            pass

    def _engine_log(self, msg: str):
        """引擎在工作线程里打日志，只能经信号回到界面线程。"""
        worker = self.worker
        if worker is not None:
            worker.sig_log.emit(str(msg))
        else:
            self.log(str(msg))

    def _engine_progress(self, i, n):
        """进度节流：只在百分比变化时发信号（2000 步从 2000 次跨线程事件
        降到 ≤100 次），否则高频 emit 会淹没主线程造成界面卡顿。"""
        if not self.worker:
            return
        pct = (i * 100) // max(1, n)
        if pct != self._last_progress_pct:
            self._last_progress_pct = pct
            self.worker.sig_progress.emit(i, n)

    def _engine_snapshot(self):
        if self.worker and self.ws.has_grid and "topographic__elevation" in self.ws.at_node:
            z = np.array(self.ws.at_node["topographic__elevation"], copy=True)
            self.worker.sig_snapshot.emit(z, self.ws.steps_done)

    def stop_workflow(self):
        for worker in (self.worker, self.sweep_worker):
            if worker is not None and worker.isRunning():
                worker.stop()
                self.log(tr("已请求停止，等待当前步完成..."))
                break

    def _set_running(self, running: bool):
        self.act_start.setEnabled(not running)
        self.act_stop.setEnabled(running)
        self.workflow_panel.set_running(running)
        self.progress.setVisible(running)
        if running:
            self.progress.setValue(0)
        self.status_label.setText(" " + (tr(" 运行中... ") if running else tr("就绪 ").strip()) + " ")
        self._update_status_pills()

    def _on_progress(self, i, n):
        self.progress.setMaximum(n)
        self.progress.setValue(i)
        if i >= n:
            self._last_progress_pct = -1

    def _on_snapshot(self, z, step=None):
        """主线程入口（worker 信号）。

        帧收集（回放/动画数据）每个快照都做——只是一次小数组复制，很便宜；
        画布绘制则合并到 ≥300ms 一次，防止高频重绘淹没界面。
        """
        self._collect_frame(z, step)
        self._pending_z = z
        if not self._refresh_timer.isActive():
            self._refresh_timer.start()

    def _do_canvas_refresh(self):
        """节流后的实际绘制（≤3.3 次/秒）。

        运行过程中只便宜更新可见的地形图。跑完或切标签再画其余视图，
        避免每个快照都在界面线程重建 3D 和坡度-面积。
        """
        self._pending_z = None
        if not self.ws.has_grid:
            return
        running = self.worker is not None and self.worker.isRunning()
        if running:
            self.canvas.update_running(self.ws)
        else:
            self.canvas.update_all(self.ws)

    def _collect_frame(self, z, step=None):
        from ..core import plots
        grid = self.ws.grid
        if grid is None or z.size != grid.number_of_nodes:
            return
        if getattr(self, "_frame_grid", None) is not grid:
            # Code-editor runs may replace the grid outside the normal new-grid flow.
            if self._frames:
                self._frames_clear()
            self._frame_grid = grid
            self._preview_nodes = None
        shape = plots.raster_shape(grid)
        if shape is not None:
            z2d = z.reshape(shape)
        else:
            # Same grid, new elevations: recompute neither the tree nor the target mesh.
            if self._preview_nodes is None:
                try:
                    self._preview_nodes = plots.preview_nodes(grid)
                except (AttributeError, ValueError, ImportError):
                    return
            z2d = z.reshape(-1)[self._preview_nodes]
        finite = np.isfinite(z2d)
        if not finite.any():
            return
        valid = z2d if finite.all() else z2d[finite]
        vmin, vmax = float(np.min(valid)), float(np.max(valid))
        self._frame_vlims[0] = vmin if self._frame_vlims[0] is None else min(self._frame_vlims[0], vmin)
        self._frame_vlims[1] = vmax if self._frame_vlims[1] is None else max(self._frame_vlims[1], vmax)
        if step is None:
            step = self.ws.history[-1][0] if self.ws.history else len(self._frames)
        title = self.ws.grid_info.get('type', '') + "  " + tr("第 {0} 步").format(step)
        z32 = np.array(z2d, dtype=np.float32, copy=True)
        self._frames.append((z32, self._frame_vlims[0], self._frame_vlims[1], title))
        self._frame_bytes += z32.nbytes
        # Preserve both endpoints once. The old [::2] + [last] repeated the
        # newest frame on odd lengths, including the first reduction at 401.
        while len(self._frames) > 400 or (self._frame_bytes > 150_000_000 and len(self._frames) > 1):
            if len(self._frames) == 2:
                self._frames = self._frames[-1:]
            else:
                self._frames = self._frames[:-1:2] + self._frames[-1:]
            self._frame_bytes = sum(f[0].nbytes for f in self._frames)
        self.act_anim.setEnabled(len(self._frames) >= 2)
        self.canvas.update_replay_range(len(self._frames))
        self._update_status_pills()

    def _frames_clear(self):
        self._frames.clear()
        self._frame_vlims = [None, None]
        self._frame_bytes = 0
        self._frame_grid = None
        self._preview_nodes = None
        self.act_anim.setEnabled(False)
        self.canvas.update_replay_range(0)
        self._update_status_pills()

    def _on_done(self, ok: bool, msg: str):
        self._refresh_timer.stop()
        self._pending_z = None
        self._set_running(False)
        self.log(tr("运行结束: {0}").format(msg) if ok else tr("运行失败: {0}").format(msg))
        if self.ws.has_grid:
            self.canvas.update_all(self.ws)
            if ok and "topographic__elevation" in self.ws.at_node:
                z = np.array(self.ws.at_node["topographic__elevation"], copy=True)
                # 引擎已在结束步骤后发送终帧，历史快照不再重复写入动画。
                wf = getattr(self, "_current_wf", {})
                name = wf.get("name", "未命名")
                if self.ws.interrupted:
                    name = f"{name} · {tr('用户中断')} ({self.ws.steps_done})"
                self.history_panel.add_snapshot(name, z, self.ws.grid_info, wf, self.ws.history)
        self.worker = None
        self._update_status_pills()
        panel = getattr(self, "lab_panel", None)
        if panel is not None:
            panel.refresh()

    # ================================================== 独立导出
    def export_current(self):
        if not self.ws.has_grid:
            QMessageBox.warning(self, tr("缺少网格"), tr("请先创建网格"))
            return
        if self._busy():
            QMessageBox.warning(self, tr("忙碌"), tr("有任务正在后台运行，请等待完成"))
            return
        dlg = ExportDialog(self, last_dir=os.getcwd())
        if not dlg.exec():
            return
        cfg = dlg.config()
        if not cfg["formats"] and not cfg["river"]:
            QMessageBox.warning(self, tr("未选择"), tr("请至少选择一种格式或勾选河网导出"))
            return
        grid = self.ws.grid
        river_min = cfg["river_min_area"] if cfg["river"] else 1e30

        def _do():
            from ..core.exporter import export_all
            export_all(grid, output_dir=cfg["dir"], dem_formats=cfg["formats"],
                       river_min_area=river_min)
            return cfg["dir"]

        self.func_worker = FuncWorker(_do)
        self.func_worker.sig_log.connect(self.log)
        self.func_worker.sig_done.connect(self._on_func_done)
        self.func_worker.start()
        self.log(tr("后台导出到 {0} ...").format(cfg["dir"]))

    def _on_func_done(self, ok, msg):
        self.log((tr("导出完成") + ": " + msg) if ok else (tr("导出失败") + ": " + msg))
        self.func_worker = None

    # ================================================== 动画导出
    def export_animation(self):
        if len(self._frames) < 2:
            QMessageBox.information(self, tr("导出演化动画..."), tr("还没有动画帧：请先运行一次模拟"))
            return
        from ..core.animate import ffmpeg_available
        flt = tr("动画 (*.gif)") + ";;" + ("MP4 (*.mp4);;" if ffmpeg_available() else tr("所有文件 (*)"))
        path, _ = QFileDialog.getSaveFileName(self, tr("导出演化动画"),
                                              "evolution.gif", flt)
        if not path:
            return
        self.anim_worker = AnimWorker(list(self._frames), path, fps=10)
        self.anim_worker.sig_log.connect(self.log)
        self.anim_worker.sig_done.connect(self._on_anim_done)
        self.log(tr("正在生成动画（{0} 帧）...").format(len(self._frames)))
        self.anim_worker.start()

    def _on_anim_done(self, ok, msg):
        self.log(msg if ok else tr("导出失败: {0}").format(msg))
        self.anim_worker = None

    # ================================================== AI 参数助手
    def open_ai_assistant(self):
        if self._busy():
            QMessageBox.warning(self, tr("忙碌"), tr("有任务正在后台运行，请等待完成"))
            return
        from .ai_dialog import AiAssistantDialog
        comp_names = list(self.registry.schemas.keys())
        plug_names = list(self.registry.plugins.keys())
        dlg = AiAssistantDialog(self.settings, comp_names, plug_names, self)
        if not dlg.exec():
            return
        wf = dlg.result_workflow()
        if not wf:
            return
        self.workflow_panel.load_workflow(wf)
        # AI 场景必须重建网格
        self.workflow_panel.rebuild_check.setChecked(True)
        self.log(tr("AI 已生成工作流: {0} ({1} 个步骤)").format(
            wf.get("name", tr("未命名")), len(wf.get("steps", []))))
        self.log(tr("AI 可能给出不完美的参数，建议点开各步骤核对后再运行"))
        QMessageBox.information(
            self, tr("AI 参数助手"),
            tr("工作流已载入。请核对各步骤参数（尤其数值量级），然后点 ▶ 运行。"))

    # ================================================== 参数扫描
    def open_sweep(self):
        if self._busy():
            QMessageBox.warning(self, tr("忙碌"), tr("有任务正在后台运行，请等待完成"))
            return
        from .sweep_dialog import SweepDialog
        dlg = SweepDialog(self.workflow_panel, self)
        if not dlg.exec():
            return
        cfg = getattr(dlg, "sweep_config", None)
        if cfg:
            self.start_sweep(cfg)

    def start_sweep(self, cfg: dict):
        """在主窗口托管扫描线程（对话框关闭不影响运行与结果窗口生命周期）。"""
        from app.workers.sim_worker import SweepWorker
        workers = max(1, min(os.cpu_count() or 4, 4))
        self.sweep_worker = SweepWorker(cfg["wf"], cfg["step_id"], cfg["param_name"],
                                        cfg["values"], self.registry.plugins,
                                        workers=workers)
        self.sweep_worker.sig_log.connect(self.log)
        self.sweep_worker.sig_progress.connect(self._on_sweep_progress)
        self.sweep_worker.sig_done.connect(self._on_sweep_done)
        self.sweep_worker.sig_result.connect(
            lambda res: self._open_sweep_result(res, cfg))
        self.progress.setMaximum(len(cfg["values"]))
        self._set_running(True)
        self.sweep_worker.start()

    def _on_sweep_progress(self, i, n):
        self.progress.setMaximum(n)
        self.progress.setValue(i)

    def _on_sweep_done(self, ok, msg):
        self._set_running(False)
        self.log(msg if ok else tr("扫描失败") + ": " + msg)

    def _open_sweep_result(self, results, cfg):
        if not results:
            return
        from .sweep_dialog import SweepResultWindow
        win = SweepResultWindow(results, cfg["param_name"], cfg["out_dir"],
                                log=self.log, parent=self)
        win.setAttribute(Qt.WA_DeleteOnClose)
        win.show()
        win.raise_()

    # ================================================== 实验报告
    def generate_report(self):
        if not self.ws.has_grid:
            QMessageBox.warning(self, tr("缺少网格"), tr("请先运行一次模拟"))
            return
        if self._busy():
            QMessageBox.warning(self, tr("忙碌"), tr("有任务正在后台运行，请等待完成"))
            return
        out = QFileDialog.getExistingDirectory(self, tr("选择报告输出目录"), os.getcwd())
        if not out:
            return
        wf = self.workflow_panel.to_workflow()
        self.func_worker = FuncWorker(lambda: self._report_job(wf, out))
        self.func_worker.sig_log.connect(self.log)
        self.func_worker.sig_done.connect(self._on_func_done)
        self.func_worker.start()
        self.log(tr("正在生成实验报告..."))

    def _report_job(self, wf, out):
        from ..core.report import generate_report
        return generate_report(self.ws, wf, out, log=lambda s: print(s))

    def _busy(self) -> bool:
        """是否有后台任务在跑（模拟/导出/报告/扫描/动画）。"""
        for w in (self.worker, self.func_worker, self.anim_worker,
                  getattr(self, "sweep_worker", None)):
            if w is not None and w.isRunning():
                return True
        return False

    # ================================================== 文件
    def save_workflow(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("保存工作流"), "my_workflow.json",
                                              tr("工作流 JSON (*.json)"))
        if not path:
            return
        wf = self.workflow_panel.to_workflow()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(wf, f, ensure_ascii=False, indent=2)
        self.log(tr("工作流已保存: {0}").format(path))
        self._add_recent(path)

    def open_workflow(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("打开工作流"), PRESET_DIR,
                                              tr("工作流 JSON (*.json)"))
        if not path:
            return
        self._open_workflow_path(path)

    def _open_workflow_path(self, path: str):
        try:
            with open(path, "r", encoding="utf-8") as f:
                wf = json.load(f)
        except Exception as e:
            QMessageBox.critical(self, tr("打开失败"), str(e))
            return
        self.workflow_panel.load_workflow(wf)
        self.log(tr("工作流已载入: {0}").format(path))
        self._add_recent(path)
        self._update_status_pills()

    def load_preset_by_name(self, name: str) -> bool:
        """按工作流 name 载入预设。找不到时提示，不再静默返回。"""
        wf = self.presets.get(name)
        if not wf:
            QMessageBox.warning(
                self, tr("预设未找到"),
                tr("没有找到名为「{0}」的预设。").format(name))
            return False
        for i in range(self.preset_list.count()):
            item = self.preset_list.item(i)
            if item is not None and item.text() == name:
                self.preset_list.setCurrentRow(i)
                break
        self.workflow_panel.load_workflow(wf)
        self.log(tr("已载入预设: {0} —— {1}").format(name, wf.get("doc", "")))
        self.log(tr("按 F5 或点【开始运行工作流】即可（预设会自动建网格）"))
        self._update_status_pills()
        panel = getattr(self, "lab_panel", None)
        if panel is not None:
            panel.refresh()
        return True

    def _load_preset(self, item):
        if item is None:
            return
        self.load_preset_by_name(item.text())

    def open_classroom_lab(self):
        """打开课堂实验停靠条。第一次启动和帮助菜单共用。

        停靠在窗口左侧，不单独浮出。以前浮在 480×640 且贴着过宽主窗口的右侧，
        小屏幕上整块停靠条（含开始运行）会落在屏幕外面。
        """
        if getattr(self, "_closing", False):
            return
        self.act_focus.setChecked(False)
        first = self.lab_panel is None
        if first:
            from .classroom_lab import ClassroomLabPanel
            self.lab_panel = ClassroomLabPanel(self)
            self.lab_dock = QDockWidget(tr("课堂实验"), self)
            self.lab_dock.setObjectName("classroom_lab")
            scroll = QScrollArea()
            scroll.setObjectName("classroom_lab_scroll")
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(self.lab_panel)
            self.lab_dock.setWidget(scroll)
            self.lab_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
            self.lab_dock.setMinimumWidth(260)
            self.addDockWidget(Qt.LeftDockWidgetArea, self.lab_dock)
            components = getattr(self, "components_dock", None)
            if components is not None:
                # One full-height tab at a time: both the lesson and component search stay usable.
                self.tabifyDockWidget(components, self.lab_dock)
        self.lab_dock.setFloating(False)
        self._fit_window_to_screen()
        self.lab_dock.show()
        self.lab_dock.raise_()

    def _fit_window_to_screen(self):
        """窗口比屏幕大时收到屏幕里，避免右侧控件画到看不见的地方。"""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        if avail.width() < 200 or avail.height() < 200:
            return
        self.setMinimumSize(min(720, avail.width()), min(480, avail.height()))
        geo = self.geometry()
        frame = self.frameGeometry()
        extra_w = max(0, frame.width() - geo.width())
        extra_h = max(0, frame.height() - geo.height())
        max_w = max(320, avail.width() - extra_w)
        max_h = max(240, avail.height() - extra_h)
        w = min(geo.width(), max_w)
        h = min(geo.height(), max_h)
        x = min(max(geo.x(), avail.x()), avail.x() + avail.width() - w - extra_w)
        y = min(max(geo.y(), avail.y()), avail.y() + avail.height() - h - extra_h)
        if (x, y, w, h) != (geo.x(), geo.y(), geo.width(), geo.height()):
            self.setGeometry(x, y, w, h)

    def _start_component_scan(self):
        """缓存缺失时在工作线程重建组件目录，不挡住第一帧。"""
        from ..core.introspection import scan_all_components
        self._set_status(tr("正在读取组件库..."))
        self.log(tr("组件库缓存不在，正在后台扫描 landlab 组件，窗口可以先用。"))
        worker = FuncWorker(scan_all_components, parent=self)
        self._scan_worker = worker
        worker.sig_result.connect(self._on_components_scanned)
        worker.sig_log.connect(self.log)
        worker.start()

    def _on_components_scanned(self, schemas):
        if not isinstance(schemas, dict) or not schemas:
            self._set_status(tr("就绪"))
            self.log(tr("组件库扫描没有得到组件。"))
            return
        self.registry.apply_schemas(schemas)
        self._fill_tree(self.search.text() if hasattr(self, "search") else "")
        self._set_status(tr("就绪"))
        self.log(tr("组件库: {0} 个 landlab 组件, {1} 个自定义插件").format(
            len(self.registry.schemas), len(self.registry.plugins)))
        panel = getattr(self, "lab_panel", None)
        if panel is not None:
            panel.refresh()

    # ================================================== 插件/帮助
    def reload_plugins(self):
        self.registry.reload()
        self._fill_tree(self.search.text())
        self.log(tr("插件已重载: 共 {0} 个自定义功能").format(len(self.registry.plugins)))

    def open_local_path(self, path: str):
        """用桌面环境打开文件或目录。"""
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(path)))

    def open_plugin_dir(self):
        self.open_local_path(plugins_dir(APP_ROOT))

    def open_dem_dir(self):
        """打开 DEM 下载保存目录（没有文件时也打开，便于用户确认位置）。"""
        from ..core.dem_fetch import downloads_dir
        QDesktopServices.openUrl(QUrl.fromLocalFile(downloads_dir()))

    def _show_wizard(self):
        from .wizard import WelcomeWizard
        WelcomeWizard(self).exec()

    def _check_on_startup(self):
        if not self._closing:
            self.check_for_updates(interactive=False)

    def check_for_updates(self, interactive: bool = True):
        """Reuse an in-flight check, and deliver its results only on the UI thread."""
        if self._closing:
            return
        if interactive:
            self.statusBar().showMessage(tr("正在检查更新..."), 5000)
        if self._update_worker is not None:
            self._update_interactive = self._update_interactive or interactive
            return

        from ..core.version import __version__
        from ..core.updater import check_for_updates as _do_check

        proxy = self.settings.value("ai_proxy", "") or None
        self._update_interactive = interactive
        worker = FuncWorker(_do_check, __version__, proxy=proxy, timeout=(3, 4), parent=self)
        self._update_worker = worker
        worker.sig_result.connect(self._show_update_result)
        worker.sig_done.connect(self._on_update_done)
        worker.finished.connect(self._finish_update_check)
        worker.start()

    @Slot(object)
    def _show_update_result(self, info):
        if self._closing or not (self._update_interactive or info.get("has_update")):
            return
        from .update_dialog import UpdateDialog

        dialog = UpdateDialog(info, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    @Slot(bool, str)
    def _on_update_done(self, ok, message):
        if not ok and self._update_interactive and not self._closing:
            QMessageBox.warning(
                self, tr("检查更新"),
                tr("无法获取更新信息，请检查网络连接或代理设置。\n错误: ") + str(message)
            )

    @Slot()
    def _finish_update_check(self):
        worker, self._update_worker = self._update_worker, None
        if worker is not None:
            worker.wait()
            worker.deleteLater()
        if self._close_after_update:
            self._close_after_update = False
            self.close()

    # ================================================== 语言切换
    def _sync_lang_actions(self):
        from ..core import i18n
        self.act_lang_zh.setChecked(i18n.is_zh())
        self.act_lang_en.setChecked(not i18n.is_zh())

    def switch_language(self, lang: str):
        from ..core import i18n
        if i18n.get_lang() == lang:
            return
        i18n.set_lang(lang)
        self.settings.setValue("lang", lang)
        self._sync_lang_actions()
        # 组件目录即时切换；完整界面文字重启后生效
        self._fill_tree(self.search.text())
        self.workflow_panel._refresh_list()
        self.log("已切换到中文显示" if lang == "zh" else "Switched to English display")
        r = QMessageBox.question(self, tr("组件显示语言 / Language"),
                                 tr("语言将在重启后完全生效，现在重启吗？"),
                                 QMessageBox.Yes | QMessageBox.No)
        if r == QMessageBox.Yes:
            import sys as _sys
            from ..core.i18n import restart_command
            self.act_focus.setChecked(False)
            self.settings.setValue("geometry", self.saveGeometry())
            self.settings.setValue("windowState", self.saveState())
            self.settings.setValue("winstate_ver", 4)
            self.settings.setValue("recent_files", self.recent_files)
            QProcess.startDetached(restart_command()[0], restart_command()[1:])
            _sys.exit(0)

    def _open_plugin_doc(self):
        doc = os.path.join(APP_ROOT, "docs", "插件开发指南.md")
        if os.path.exists(doc):
            self.open_local_path(doc)

    def _set_status(self, text: str):
        self.status_label.setText(f" {text} ")
        self._update_status_pills()

    def _update_status_pills(self):
        if hasattr(self, "pill_grid") and hasattr(self, "ws"):
            if self.ws.has_grid:
                if self.plot_stack.currentWidget() is self.start_surface:
                    self._show_plots()
                shape = getattr(self.ws.grid, "shape", None)
                kind = (f"{shape[0]}×{shape[1]}" if shape and len(shape) == 2
                        else self.ws.grid_info.get("type", tr("非规则")))
                self.pill_grid.setText(tr("网格: {0} ({1:,} 节点)").format(
                    kind, self.ws.grid.number_of_nodes))
            else:
                self.pill_grid.setText(tr("网格: 未初始化"))
        if hasattr(self, "pill_steps") and hasattr(self, "workflow_panel"):
            steps = len(getattr(self.workflow_panel, "steps", []))
            self.pill_steps.setText(tr("步骤: {0} 步").format(steps))
        if hasattr(self, "pill_frames") and hasattr(self, "_frames"):
            self.pill_frames.setText(tr("动画: {0} 帧").format(len(self._frames)))

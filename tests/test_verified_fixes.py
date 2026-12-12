# -*- coding: utf-8 -*-
"""
排查验证：6 个已修复 bug 的最小复现 + 回归断言。
运行: QT_QPA_PLATFORM=offscreen python tests/test_verified_fixes.py
覆盖: 缓存版本戳 / 参数去重 / int留空语义 / 缺组件预校验 /
      工作流网格配置保存与沿用 / 完整点击运行冒烟
"""
import io
import json
import os
import sys
import time
from contextlib import contextmanager
from unittest.mock import patch

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
msgs = []

from app.gui.style import apply  # noqa: E402
apply(app)


def test_1_cache_version_stamp():
    from app.core import introspection as I
    s = I.scan_all_components()          # 旧格式/篡改 → 自动重建
    cache = json.load(open(os.path.join(os.path.dirname(I.__file__),
                                        "components_cache.json"), encoding="utf-8"))
    assert "_meta" in cache and "components" in cache
    cache["_meta"]["landlab_version"] = "0.0-old"
    cache["components"]["X_stale"] = {"name": "X_stale"}
    path = os.path.join(os.path.dirname(I.__file__), "components_cache.json")
    json.dump(cache, open(path, "w", encoding="utf-8"), ensure_ascii=False)
    s = I.scan_all_components()
    assert "X_stale" not in s, "过期缓存应被拒绝"


def test_2_no_duplicate_params():
    from app.core import introspection as I
    s = I.scan_all_components()
    for comp in ("FlowAccumulator", "LossyFlowAccumulator"):
        names = [p["name"] for p in s[comp]["params"]]
        assert len(names) == len(set(names)), f"{comp} 参数重复: {names}"


def test_3_int_empty_skipped():
    from app.gui.form_builder import ParamForm
    f = ParamForm([{"name": "n", "type": "int", "default": 3}])
    f.set_values({"n": None})
    assert f.values() == {}
    f.set_values({"n": 7})
    assert f.values() == {"n": 7}


def _wait_until(predicate, seconds=20):
    deadline = time.monotonic() + seconds
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(20)
    assert predicate(), "等待应用进入预期状态超时"


@contextmanager
def _fresh_window():
    from app.gui.main_window import MainWindow

    def record(*args, **kwargs):
        msgs.append(args)
        return QMessageBox.StandardButton.Ok

    # Scope stubs to the test: other Qt tests share the same process and class.
    with patch.object(QMessageBox, "critical", staticmethod(record)), \
         patch.object(QMessageBox, "warning", staticmethod(record)), \
         patch.object(QMessageBox, "information", staticmethod(record)):
        settings = QSettings("LandlabGUI", "main")
        settings.setValue("wizard_seen", True)
        settings.setValue("classroom_seen", True)
        win = MainWindow()
        try:
            _wait_until(lambda: win.registry.components_ready)
            yield win
        finally:
            win.close()
            app.processEvents()


def test_4_missing_component_blocked_before_grid():
    msgs.clear()
    with _fresh_window() as win:
        win.preset_list.setCurrentRow(0)
        win._load_preset(win.preset_list.item(0))
        win.workflow_panel.steps.append({"id": "bad", "kind": "component",
                                         "component": "DeletedComponent",
                                         "params": {}, "when": "every_step"})
        win.run_workflow()
        assert win.worker is None and any("DeletedComponent" in str(a) for a in msgs)


def test_5_workflow_grid_config_roundtrip():
    with _fresh_window() as win:
        win.preset_list.setCurrentRow(0)
        win._load_preset(win.preset_list.item(0))
        win.workflow_panel.grid_cfg = {"type": "RasterModelGrid",
                                       "params": {"shape": [20, 30], "xy_spacing": 100.0}}
        win.workflow_panel.rebuild_check.setChecked(False)
        wf = win.workflow_panel.to_workflow("rt")
        assert wf.get("grid") and wf.get("grid_rebuild") is False
        win.workflow_panel.load_workflow(json.loads(json.dumps(wf)))
        assert win.workflow_panel.rebuild_check.isChecked() is False

        from app.core.engine import Engine
        from app.core.plugin_loader import load_plugins
        from app.core.workspace import Workspace
        plugins = load_plugins(log=lambda s: None)
        ws = Workspace()
        ws.log_fn = lambda s: None
        try:
            Engine(ws, plugins, log=lambda s: None, snapshot=lambda: None).run(
                json.loads(json.dumps(wf)))
            raise AssertionError("无网格时应报错")
        except RuntimeError as e:
            assert "沿用当前网格" in str(e)
        Engine(ws, plugins, log=lambda s: None, snapshot=lambda: None)._build_grid(wf["grid"])
        n0 = ws.grid.number_of_nodes
        Engine(ws, plugins, log=lambda s: None, snapshot=lambda: None).run(
            json.loads(json.dumps(wf)))
        assert ws.grid.number_of_nodes == n0


def test_6_click_run_end_to_end():
    with _fresh_window() as win:
        win.preset_list.setCurrentRow(0)
        win._load_preset(win.preset_list.item(0))
        win.workflow_panel.n_steps.setValue(20)
        win.workflow_panel.refresh_every.setValue(5)
        win.workflow_panel.do_export.setChecked(False)
        win.workflow_panel.btn_run_big.click()
        assert win.worker is not None, "点击运行后应创建 SimWorker"
        # Wait for MainWindow's queued completion handler, not an independently
        # connected signal which may already have fired in the worker thread.
        _wait_until(lambda: win.worker is None, seconds=45)
        assert len(win.history_panel.snapshots) == 1


if __name__ == "__main__":
    import numpy as np  # noqa: F401  (engine 运行依赖)
    for fn in [test_1_cache_version_stamp, test_2_no_duplicate_params,
               test_3_int_empty_skipped, test_4_missing_component_blocked_before_grid,
               test_5_workflow_grid_config_roundtrip, test_6_click_run_end_to_end]:
        fn()
        print("PASS", fn.__name__)
    print("排查验证: 全部通过")

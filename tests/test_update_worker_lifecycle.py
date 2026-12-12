"""Closing during an update check must not crash or reopen a dialog."""
import threading
import time

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from app.core import updater
from app.core.introspection import scan_all_components
from app.gui import main_window


def test_dedup_and_defer_close_until_update_worker_is_finished(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    scan_all_components()
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("wizard_seen", True)
    entered, allow_return = threading.Event(), threading.Event()
    calls = []

    def check(*args, **kwargs):
        calls.append(args)
        entered.set()
        allow_return.wait(5)
        return {"has_update": True}

    monkeypatch.setattr(main_window, "QSettings", lambda *_: settings)
    monkeypatch.setattr(updater, "check_for_updates", check)
    window = main_window.MainWindow()
    window.show()
    worker = None
    try:
        window.check_for_updates(False)
        worker = window._update_worker
        assert entered.wait(2)
        window.check_for_updates(True)
        assert window._update_worker is worker
        assert len(calls) == 1
        assert not window.close()
        assert window.isVisible()
        assert window._close_after_update
        allow_return.set()
        deadline = time.monotonic() + 5
        while window.isVisible() and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert window._update_worker is None
        assert not window.isVisible()
    finally:
        allow_return.set()
        if window._update_worker is not None:
            window._update_worker.wait(5000)
        window.close()
        app.processEvents()

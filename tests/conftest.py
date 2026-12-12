"""Qt regressions should not initiate the app's live startup update request."""
import pytest


@pytest.fixture(autouse=True)
def offline_startup_updates(monkeypatch):
    from app.gui.main_window import MainWindow

    monkeypatch.setattr(MainWindow, "_check_on_startup", lambda self: None)

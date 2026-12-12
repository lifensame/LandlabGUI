"""Run with python tests/test_workbench_design.py (isolated settings, offline Qt)."""
import os
import sys
import tempfile
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import Qt, QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.core import i18n
from app.core.classroom import PRESET_NAME
from app.core.introspection import scan_all_components
from app.gui import main_window, style


def test_workbench_shortcuts_and_responsive_layout():
    app = QApplication.instance() or QApplication(sys.argv)
    language = i18n.get_lang()
    style.apply(app)
    scan_all_components()  # complete the real inventory before typing in its search field
    with tempfile.TemporaryDirectory() as directory:
        settings = QSettings(os.path.join(directory, "ui.ini"), QSettings.IniFormat)
        settings.setValue("wizard_seen", True)
        settings.setValue("lang", "en")
        with (patch.object(main_window, "QSettings", return_value=settings),
              patch.object(main_window.MainWindow, "check_for_updates", lambda *a, **kw: None)):
            window = main_window.MainWindow()
            try:
                window.resize(1280, 720)
                window.show()
                window.activateWindow()
                app.processEvents()
                assert window.start_surface.isVisible()
                assert window.start_surface.presets.text() == "Choose preset"
                panel = window.workflow_panel
                window.start_surface.presets.click()
                assert window.library_tabs.currentIndex() == 1
                item = window.preset_list.findItems(PRESET_NAME, Qt.MatchExactly)[0]
                window.preset_list.setCurrentItem(item)
                QTest.keyClick(window.preset_list, Qt.Key_Return)
                assert panel.name_edit.text() == PRESET_NAME
                assert panel.duration_label.text() == "10,000 yr"
                panel.dt.setValue(0.125)
                assert panel.duration_label.text() == "5 yr"
                for control in (panel.n_steps, panel.dt, panel.history_every):
                    assert control.height() >= control.fontMetrics().height()
                assert not panel.out_dir.isVisible()
                panel.do_export.click()
                app.processEvents()
                assert panel.out_dir.isVisible()
                panel.do_export.click()

                QTest.keyClick(window, Qt.Key_K, Qt.ControlModifier)
                app.processEvents()
                assert window.search.hasFocus()
                window.search.setText("FastscapeEroder")
                QTest.keyClick(window.search, Qt.Key_Down)
                assert window.tree.currentItem() is not None
                before = len(panel.steps)
                QTest.keyClick(window.tree, Qt.Key_Return)
                assert len(panel.steps) == before + 1

                window.start_surface.skip.click()
                assert window.canvas.isVisible()
                QTest.keyClick(window, Qt.Key_L, Qt.ControlModifier)
                assert window.console_dock.isHidden()
                QTest.keyClick(window, Qt.Key_F11)
                app.processEvents()
                assert window.components_dock.isHidden()
                assert window.center_tabs.isHidden()
                assert window.canvas.isVisible()
                QTest.keyClick(window, Qt.Key_F11)
                app.processEvents()
                assert window.console_dock.isHidden(), "Focus must not reopen closed docks"
                assert window.center_tabs.isVisible()
                assert window.components_dock.isVisible()

                # Selecting another workspace should exit focus and show that tab.
                QTest.keyClick(window, Qt.Key_F11)
                QTest.keyClick(window, Qt.Key_3, Qt.ControlModifier)
                assert window.history_panel.isVisible()
                assert not window.act_focus.isChecked()
                assert window.library_tabs.currentIndex() == 2
                window.resize(800, 600)
                app.processEvents()
                assert window.workflow_scroll.verticalScrollBar().maximum() > 0
                assert window.workflow_scroll.horizontalScrollBar().maximum() > 0
            finally:
                window.close()
                i18n.set_lang(language)


if __name__ == "__main__":
    test_workbench_shortcuts_and_responsive_layout()
    print("PASS workbench keyboard, focus and compact layouts")

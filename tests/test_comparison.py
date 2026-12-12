"""Run directly: QT_QPA_PLATFORM=offscreen python tests/test_comparison.py"""

import csv
import io
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from app.core.comparison import Change
from app.core.engine import Engine
from app.core.i18n import get_lang, set_lang
from app.core.plugin_loader import load_plugins
from app.core.workspace import Workspace
from app.gui.history_panel import CompareDialog, HistoryPanel, RunSnapshot
from app.gui.workflow_panel import WorkflowPanel


def snap(z, kind="RasterModelGrid", **params):
    p = {"shape": [2, 3], "xy_spacing": [3, 4], "xy_of_lower_left": [10, 50], **params}
    return RunSnapshot("", z, {"type": kind, "params": p}, {}, [])


class TestComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_registered_grid_required(self):
        z = np.arange(6)
        a = snap(z)
        self.assertEqual(a.layout.extent, (8.5, 17.5, 48, 56))
        for b in (snap(z, shape=[3, 2]), snap(z, xy_spacing=[3, 3]),
                  snap(z, xy_of_lower_left=[0, 50]), snap(z, xy_of_reference=[1, 1]),
                  snap(z, kind="HexModelGrid"), snap(z, kind="RasterModelGrid(在线DEM)"),
                  snap(z, kind="RasterModelGrid(来自DEM)", dem="test.asc"),
                  snap([np.nan] * 6)):
            self.assertIsNone(Change.between(a, b))
        self.assertIsNone(Change.between(snap(z, kind="RasterModelGrid(来自DEM)", dem="a.asc"),
                                         snap(z, kind="RasterModelGrid(来自DEM)", dem="b.asc")))
        dialog = CompareDialog(a, snap(z, shape=[3, 2]))
        self.assertFalse(dialog.save_button.isEnabled())
        dialog.close()

    def test_same_place_name_is_not_registration(self):
        panel = HistoryPanel(None)
        info = {"type": "RasterModelGrid(在线DEM)", "params": {"shape": [2, 3], "区域": "X"}}
        for i in (info, info, info.copy()):
            panel.add_snapshot("test", np.arange(6), i, {}, [])
        a, b, c = panel.snapshots
        self.assertIsNotNone(Change.between(a, b))
        self.assertIsNone(Change.between(a, c))
        panel.close()

    def test_pair_mask_and_precision(self):
        z = np.full(6, 5000.0)
        a = snap(z)
        z[0] += .00001
        b = snap(z)
        z[1] = 0
        self.assertAlmostEqual(Change.between(a, b).maximum, .00001, places=9)
        self.assertEqual(b.z[1], 5000)
        a = snap([0, np.nan, 2, 3, np.inf, -9999], nodata_value=-9999)
        b = snap([2, 1, 1, 3, 0, 1])
        d = Change.between(a, b)
        self.assertEqual(d.count, 3)
        self.assertAlmostEqual(d.mean, 1 / 3)
        self.assertEqual(d.counts(0), (1, 1, 1))
        self.assertEqual(d.counts(1), (1, 0, 2))
        text = b"".join(d.csv_chunks(1, 3, 7, block=2)).decode()
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual([r["node_id"] for r in rows], ["0", "2", "3"])
        self.assertEqual([r["change_class"] for r in rows], ["rise", "within", "within"])
        self.assertEqual(rows[2]["grid_y"], "54.0")
        self.assertEqual(rows[1]["grid_x"], "16.0")
        self.assertEqual(rows[1]["B_minus_A_m"], "-1.0")

    def test_ctrl_selection_swap_threshold_and_export(self):
        lang = get_lang()
        self.addCleanup(set_lang, lang)
        set_lang("en")
        panel = HistoryPanel(None)
        panel.resize(400, 400)
        panel.show()
        self.addCleanup(panel.close)
        for x in [0, 2]:
            panel.add_snapshot("test", np.arange(6) + x, snap(np.arange(6)).grid_info, {}, [])
        self.app.processEvents()
        for row, mod in enumerate((Qt.NoModifier, Qt.ControlModifier)):
            point = panel.listw.visualItemRect(panel.listw.item(row)).center()
            QTest.mouseClick(panel.listw.viewport(), Qt.LeftButton, mod, point)
        self.assertEqual(len(panel._selected()), 2)
        roles = []
        with patch.object(CompareDialog, "exec", lambda d: roles.append((d.a.number, d.b.number))):
            panel.compare_selected()
            self.assertEqual(roles, [(1, 2)])
        dialog = CompareDialog(*panel.snapshots)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        self.assertEqual(dialog.change.mean, 2)
        axes = [ax for ax in dialog.figure.axes if ax.images]
        self.assertEqual(axes[0].images[0].get_clim(), axes[1].images[0].get_clim())
        self.assertEqual(axes[2].images[0].get_clim(), (-2, 2))
        dialog.swap_button.click()
        self.assertEqual(dialog.change.mean, -2)
        self.assertIn("Lower 6", dialog.counts.text())
        dialog.threshold.setValue(2)
        self.assertIn("Within ± 6", dialog.counts.text())
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "Δz.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(out), "")):
                dialog.save_button.click()
                self.assertFalse(dialog.swap_button.isEnabled())
                for _ in range(100):
                    QTest.qWait(10)
                    if dialog._file is None:
                        break
                self.assertTrue(dialog.save_button.isEnabled())
                text = out.read_text(encoding="utf-8")
                rows = list(csv.DictReader(io.StringIO(text)))
                self.assertEqual(len(rows), 6)
                self.assertEqual((rows[0]["run_A"], rows[0]["run_B"]), ("2", "1"))
                self.assertEqual(float(rows[0]["B_minus_A_m"]), -2)
                self.assertEqual(rows[0]["change_class"], "within")
                dialog.swap_button.click()
                dialog.save_button.click()
                dialog.reject()
                self.assertEqual(out.read_text(encoding="utf-8"), text)

    def test_rollback_and_continue_real_uplift(self):
        ws = Workspace()
        ws.log_fn = lambda s: None
        plugins = load_plugins(log=ws.log_fn)
        reg = SimpleNamespace(plugins=plugins, get=lambda name: None)
        wf = {"name": "test", "grid": {"type": "RasterModelGrid", "params": {
                  "shape": [5, 6], "xy_spacing": [3, 4]}}, "terrain": {"mode": "flat", "slope": 0},
              "time": {"n_steps": 3, "dt": 10, "history_every": 2}, "boundary": "south_open",
              "steps": [{"kind": "plugin", "id": "uplift", "plugin": "构造抬升(4种模式)",
                         "params": {"rate": .1, "mode": "uniform"}}]}
        engine = Engine(ws, plugins, log=ws.log_fn)
        engine.run(wf)
        editor = WorkflowPanel(ws, reg)
        self.addCleanup(editor.close)
        mw = SimpleNamespace(ws=ws, registry=reg, _busy=lambda: False, log=ws.log_fn,
                             canvas=SimpleNamespace(update_all=lambda _: None), lab_panel=None,
                             _frames_clear=lambda: None, _update_status_pills=lambda: None,
                             workflow_panel=editor)
        panel = HistoryPanel(mw)
        self.addCleanup(panel.close)
        elev = "topographic__elevation"
        panel.add_snapshot("test", ws.at_node[elev], ws.grid_info, wf, ws.history)
        wf["steps"][0]["params"]["rate"] = 99
        ws.at_node[elev][:] = 0
        panel.listw.setCurrentRow(0)
        with patch.object(QMessageBox, "information"), patch.object(QMessageBox, "critical") as error:
            panel.rollback_selected()
            self.assertFalse(error.called, error.call_args)
        self.assertEqual(ws.steps_done, 3)
        self.assertTrue(np.allclose(ws.at_node[elev][ws.grid.core_nodes], 3))
        restored = editor.to_workflow()
        self.assertFalse(restored["grid_rebuild"])
        self.assertNotIn("terrain", restored)
        engine.run(restored)
        self.assertTrue(np.allclose(ws.at_node[elev][ws.grid.core_nodes], 6))
        self.assertEqual(panel.snapshots[0].z.max(), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)

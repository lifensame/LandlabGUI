"""3.0 execution, grid and parameter-sweep regressions.

Run from the repository root: python tests/test_engine_v3_reliability.py
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.engine import Engine, normalize_steps, validate_workflow_dependencies
from app.core.sweep import run_sweep
from app.core.workspace import Workspace


def quiet(*_args):
    pass


def workflow(n_steps=5):
    return {
        "name": "test",
        "grid": {"type": "RasterModelGrid", "params": {"shape": [5, 6], "xy_spacing": 1.0}},
        "time": {"dt": 1, "n_steps": n_steps, "refresh_every": 2, "history_every": 3},
        "steps": [{"id": "p1", "kind": "plugin", "plugin": "raise", "params": {"rate": 1.0}}],
    }


def uplift(ws, params):
    ws.at_node["topographic__elevation"][:] += params["rate"] * ws.dt


class RunTests(unittest.TestCase):
    def setUp(self):
        self.ws = Workspace()
        self.ws.log_fn = quiet
        self.plugins = {"raise": SimpleNamespace(fn=uplift)}
        self.frames = []
        self.engine = Engine(self.ws, self.plugins, log=quiet, snapshot=self.snapshot)

    def snapshot(self):
        self.frames.append((self.ws.steps_done, self.ws.at_node["topographic__elevation"][0]))

    def test_cancel_does_not_run_end_steps_or_duplicate_frame(self):
        wf = workflow()
        wf["steps"].append(dict(wf["steps"][0], id="finish", when="once_at_end",
                                params={"rate": 1000.0}))
        self.engine._stop = lambda: self.ws.steps_done >= 2
        self.engine.run(wf)
        self.assertEqual(self.frames, [(2, 2)])
        self.assertTrue(self.ws.interrupted)
        self.assertIsNone(self.ws.completed_name)
        self.assertEqual(self.ws.at_node["topographic__elevation"][0], 2.0)

        self.engine._stop = lambda: False
        self.frames.clear()
        self.engine.run(wf)
        self.assertEqual(self.frames, [(2, 2), (4, 4), (5, 1005)])
        self.assertEqual(self.ws.completed_name, "test")
        self.assertFalse(self.ws.interrupted)

    def test_cancel_during_last_step_skips_end_and_retains_exact_state(self):
        wf = workflow(3)
        wf["steps"].append(dict(wf["steps"][0], id="finish", when="once_at_end"))
        self.engine._stop = lambda: self.ws.steps_done == 3
        self.engine.run(wf)
        self.assertTrue(self.ws.interrupted)
        self.assertEqual(self.frames, [(2, 2), (3, 3)])
        self.assertIsNone(self.ws.completed_name)

    def test_failed_export_or_invalid_grid_cannot_leave_completion_marker(self):
        wf = workflow()
        self.engine.run(wf)
        with patch.object(self.engine, "_export", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.engine.run(dict(wf, outputs={"dir": "unused"}))
        self.assertIsNone(self.ws.completed_name)
        with self.assertRaises(ValueError):
            self.engine.run(dict(wf, grid={"type": "MissingGrid"}))
        self.assertEqual(self.ws.steps_done, 0)
        self.assertEqual(self.ws.history, [])
        self.assertIsNone(self.ws.completed_name)

    def test_reuse_keeps_elevation_and_switching_grids_clears_state(self):
        wf = workflow()
        self.engine.run(wf)
        self.engine.run(dict(wf, grid_rebuild=False, terrain={"mode": "flat", "slope": 0}))
        self.assertEqual(self.ws.at_node["topographic__elevation"][0], 10)
        self.engine._build_grid(wf["grid"])
        self.assertIsNone(self.ws.completed_name)
        self.assertEqual(self.ws.steps_done, 0)
        self.assertFalse(self.ws.history)

    def test_dem_header_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "地形.asc"
            path.write_text("ncols 3\nnrows 3\nxllcorner 10\nyllcorner 20\ncellsize 2\n"
                            "NODATA_value -1234\n1 2 3\n4 -1234 6\n7 8 9\n", encoding="utf-8-sig")
            self.engine._load_dem(str(path))
        params = self.ws.grid_info["params"]
        self.assertEqual(params["nodata_value"], -1234)
        self.assertEqual(params["shape"], [3, 3])
        self.assertEqual(params["xy_spacing"], 2)
        self.assertEqual(params["xy_of_lower_left"], [11, 21])

    def test_outlets_are_downslope(self):
        self.engine._build_grid(workflow()["grid"])
        for direction, edge in (("E", (slice(None), -1)), ("W", (slice(None), 0)),
                                ("N", (-1, slice(None))), ("S", (0, slice(None)))):
            self.ws.init_terrain(mode="flat", slope=1, slope_dir=direction)
            z = self.ws.at_node["topographic__elevation"].reshape(self.ws.grid.shape)
            np.testing.assert_array_equal(z[edge], 0.0)
            self.assertGreater(z.max(), 0.0)

    def test_component_bindings_use_unique_ids_and_are_not_reused_across_runs(self):
        class Add:
            def __init__(self, grid, rate):
                self.z = grid.at_node["topographic__elevation"]
                self.rate = rate

            def run_one_step(self, *, dt):
                self.z[:] += self.rate * dt

        steps = [{"component": "Add", "id": "s1", "params": {"rate": rate}}
                 for rate in (1, 10)]
        steps.append({"component": "Add", "params": {"rate": 100}})
        wf = dict(workflow(), steps=steps)
        self.assertEqual([s["id"] for s in normalize_steps(steps)], ["s1", "s2", "s3"])
        with patch("app.core.engine._landlab_components", return_value=SimpleNamespace(Add=Add)):
            with patch.object(Engine, "_bind_step", wraps=Engine._bind_step) as bind:
                self.engine.run(wf)
                self.assertEqual(bind.call_count, 3)  # exactly once per step, not per iteration
                self.assertEqual(self.frames[-1], (5, 555))
                wf["time"]["dt"] = 2
                self.engine.run(wf)
                self.assertEqual(bind.call_count, 6)
                self.assertEqual(self.frames[-1], (5, 1110))
        self.assertNotIn("id", steps[2])

    def test_preflight_observes_actual_phase_order_and_original_row_numbers(self):
        schemas = {"router": {"output_fields": [{"name": "area", "intent": "out"}]},
                   "erosion": {"input_fields": [{"name": "area", "intent": "in"}]}}
        router = {"component": "router", "when": "once_at_end"}
        erosion = {"component": "erosion"}
        issues = validate_workflow_dependencies({"steps": [router, erosion]}, schemas)
        self.assertEqual([(i["step_index"], i["missing_field"]) for i in issues], [(2, "area")])
        router["when"] = "once_at_start"
        self.assertFalse(validate_workflow_dependencies({"steps": [erosion, router]}, schemas))

    def test_analysis_failure_is_not_mistaken_for_a_required_argument(self):
        class Analysis:
            def calc_aux(self, arg):
                raise AssertionError("must skip this method")

            def calculate_value(self):
                raise TypeError("invalid data")

        with self.assertRaisesRegex(TypeError, "invalid data"):
            self.engine._run_analysis(Analysis(), "analysis")

    def test_bad_time_and_unknown_phase_rejected_before_replacing_grid(self):
        wf = workflow()
        self.engine.run(wf)
        old_grid = self.ws.grid
        for bad in (dict(wf, time={"dt": float("nan")}), dict(wf, time={"n_steps": -1}),
                    dict(wf, steps=[{"when": "invalid", "component": "A"}])):
            with self.assertRaises(ValueError):
                self.engine.run(bad)
            self.assertIs(self.ws.grid, old_grid)
            self.assertIsNone(self.ws.completed_name)


class SweepTests(unittest.TestCase):
    def test_stop_is_cooperative_and_excludes_partial_groups(self):
        for workers in (1, 2):
            with self.subTest(workers=workers):
                stop = threading.Event()
                progress = []
                calls = []

                def cancel(ws, params):
                    calls.append(params["rate"])
                    stop.set()

                results = run_sweep(workflow(100), "p1", "rate", [1, 2, 3, 4],
                                    {"raise": SimpleNamespace(fn=cancel)}, workers=workers,
                                    log=quiet, progress=lambda i, n: progress.append(i),
                                    stop=stop.is_set)
                self.assertEqual(results, [])
                self.assertGreater(len(calls), 0)
                self.assertLessEqual(len(calls), workers)
                self.assertNotIn(4, progress)

    def test_stop_after_first_valid_group_retains_it(self):
        stop = threading.Event()

        def progress(i, n):
            if i == 1:
                stop.set()

        results = run_sweep(workflow(), "p1", "rate", [2, 3, 4],
                            {"raise": SimpleNamespace(fn=uplift)}, workers=1, log=quiet,
                            stop=stop.is_set, progress=progress)
        self.assertEqual([(r["value"], r["mean"]) for r in results], [(2, 10)])

    def test_parallel_sweep_keeps_input_order_and_global_logging(self):
        saved = logging.root.manager.disable
        try:
            logging.disable(logging.ERROR)
            results = run_sweep(workflow(), "p1", "rate", [3.0, 2.0, 1.0],
                                {"raise": SimpleNamespace(fn=uplift)}, workers=2, log=quiet)
            self.assertEqual(logging.root.manager.disable, logging.ERROR)
        finally:
            logging.disable(saved)
        self.assertEqual([r["value"] for r in results], [3.0, 2.0, 1.0])
        self.assertEqual([r["mean"] for r in results], [15.0, 10.0, 5.0])


if __name__ == "__main__":
    unittest.main(verbosity=2)

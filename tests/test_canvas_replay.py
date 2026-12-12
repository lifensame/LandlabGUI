"""Headless playback/geometry regression tests. Run: python tests/test_canvas_replay.py"""
import os
from pathlib import Path
import sys
from types import SimpleNamespace

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
from PySide6.QtWidgets import QApplication

from app.core import plots
from app.core.animate import frame_limits
from app.core.workspace import Workspace
from app.gui.canvas_panel import CanvasPanel
from app.gui.main_window import MainWindow
from landlab import HexModelGrid, RasterModelGrid


def _workspace(grid):
    ws = Workspace()
    ws.log_fn = lambda *_: None
    ws.set_grid(grid, {"type": type(grid).__name__})
    grid.at_node["topographic__elevation"] = np.arange(grid.number_of_nodes, dtype=float)
    return ws


def _capture(ws, canvas):
    # Use the application's actual collection path, without starting its online update check.
    win = SimpleNamespace(ws=ws, canvas=canvas, act_anim=SimpleNamespace(setEnabled=lambda _: None),
                          _frames=[], _frame_vlims=[None, None], _frame_bytes=0,
                          _update_status_pills=lambda: None)
    win._frames_clear = lambda: MainWindow._frames_clear(win)
    canvas.set_frames_provider(lambda: win._frames)
    return win


def test_replay_uses_one_artist_and_reads_the_displayed_frame():
    app = QApplication.instance() or QApplication([])
    panel = CanvasPanel()
    try:
        ws = _workspace(RasterModelGrid((6, 8), xy_spacing=(2, 3), xy_of_lower_left=(50, -20)))
        calls = []
        panel.view_ready.connect(lambda: calls.append(True))
        panel.update_all(ws)
        panel.update_running(ws)
        assert calls == [True]
        extent = (49, 65, -21.5, -3.5)
        assert tuple(panel._terrain_img.get_extent()) == extent
        win = _capture(ws, panel)
        for i in range(4):
            MainWindow._collect_frame(win, ws.at_node["topographic__elevation"] + i * 100, i * 3)
        assert panel.frame_label.text() == "4/4"
        assert frame_limits(win._frames) == (0, 347)
        panel.replay_speed.setCurrentIndex(2)
        panel.btn_play.click()
        assert panel._replay_timer.isActive() and panel._replay_timer.interval() == 50
        assert panel.slider.value() == 0 and panel.frame_label.text() == "1/4"
        image, ax = panel._replay_img, panel.tab_terrain.ax
        assert image.get_clim() == (0, 347) and tuple(image.get_extent()) == extent
        assert not panel.btn_pick.isEnabled()
        ax.set_xlim(50, 60)
        panel._replay_tick()
        assert panel._replay_img is image and panel.tab_terrain.ax is ax
        assert tuple(ax.get_xlim()) == (50, 60) and len(ax.figure.axes) == 2
        np.testing.assert_array_equal(image.get_array(), win._frames[1][0])
        assert win._frames[1][3] in ax.get_title()
        panel._on_click(SimpleNamespace(canvas=panel.tab_terrain.canvas, inaxes=ax, xdata=52., ydata=-17.))
        assert "109" in panel.info_label.text()  # The live workspace would report 9.
        assert not panel._replay_timer.isActive()
        panel.btn_play.click()
        panel._replay_tick()
        panel._replay_tick()
        assert not panel._replay_timer.isActive() and panel.frame_label.text() == "4/4"
        panel.btn_play.click()
        assert panel.slider.value() == 0
        panel.btn_live.click()
        assert not panel._replay_timer.isActive()
        assert panel._replay_img is None and panel.btn_pick.isEnabled()
        np.testing.assert_array_equal(panel._terrain_img.get_array().ravel(),
                                      ws.at_node["topographic__elevation"])
        panel.btn_play.click()
        panel.setCurrentIndex(1)
        assert not panel._replay_timer.isActive()
        win._frames_clear()
        assert not panel.btn_play.isEnabled() and not panel.frame_label.text()
    finally:
        panel.close()


def test_preview_cache_reused_for_hex_and_reset_for_new_grid():
    from scipy.interpolate import griddata
    app = QApplication.instance() or QApplication([])
    panel = CanvasPanel()
    try:
        grid = HexModelGrid((10, 10), spacing=10)
        ws = _workspace(grid)
        panel.update_all(ws)
        win = _capture(ws, panel)
        z = ws.at_node["topographic__elevation"]
        MainWindow._collect_frame(win, z)
        lookup = win._preview_nodes
        MainWindow._collect_frame(win, z + 5)
        assert lookup is win._preview_nodes
        x, y = grid.x_of_node, grid.y_of_node
        xi, yi = np.meshgrid(np.linspace(x.min(), x.max(), 80),
                             np.linspace(y.min(), y.max(), 80))
        expected = griddata((x, y), z, (xi, yi), method="nearest")
        np.testing.assert_array_equal(win._frames[0][0], expected)
        panel.slider.setValue(0)
        np.testing.assert_array_equal(panel._replay_img.get_array(), expected)
        # Even a rectangle-shaped hex grid is staggered, not an image lattice.
        grid2 = HexModelGrid((10, 10), spacing=3, node_layout="rect")
        assert plots.raster_shape(grid2) is None
        win.ws = _workspace(grid2)
        MainWindow._collect_frame(win, win.ws.at_node["topographic__elevation"])
        assert win._preview_nodes is not lookup and len(win._frames) == 1
        assert win._frames[0][0].shape == (80, 80)
    finally:
        panel.close()


def test_collected_frames_are_independent_finite_and_thinned_once():
    ws = _workspace(RasterModelGrid((4, 6)))
    stub = SimpleNamespace(set_frames_provider=lambda fn: None, update_replay_range=lambda n: None)
    win = _capture(ws, stub)
    z = np.zeros(ws.grid.number_of_nodes, dtype=np.float32)
    MainWindow._collect_frame(win, z * np.nan)
    assert not win._frames
    for i in range(401):
        z.fill(i)
        MainWindow._collect_frame(win, z, i)
    assert len(win._frames) == 201
    assert [f[0][0, 0] for f in win._frames] == list(range(0, 401, 2))
    assert win._frame_bytes == sum(f[0].nbytes for f in win._frames)


def test_vectorized_profile_matches_scalar_landlab_and_nearest_hex():
    for grid in (RasterModelGrid((24, 35), xy_spacing=(2, 3), xy_of_lower_left=(50, -20)),
                 HexModelGrid((10, 12), spacing=7)):
        x, y = grid.x_of_node, grid.y_of_node
        a = (x.min() + .81, y.min() + .65)
        b = (x.max() - .35, y.max() - .74)
        z = np.arange(grid.number_of_nodes, dtype=float)
        d, heights = plots.sample_profile(grid, z, a, b)
        assert np.isclose(d[-1], np.hypot(b[0] - a[0], b[1] - a[1]))
        expected = []
        for t in np.linspace(0, 1, 300):
            px, py = a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])
            if isinstance(grid, RasterModelGrid):
                expected.append(z[grid.find_nearest_node((px, py))])
            else:
                expected.append(z[np.argmin((x - px) ** 2 + (y - py) ** 2)])
        np.testing.assert_allclose(heights, expected)


if __name__ == "__main__":
    for test in (test_replay_uses_one_artist_and_reads_the_displayed_frame,
                 test_preview_cache_reused_for_hex_and_reset_for_new_grid,
                 test_collected_frames_are_independent_finite_and_thinned_once,
                 test_vectorized_profile_matches_scalar_landlab_and_nearest_hex):
        test()
        print("PASS", test.__name__)

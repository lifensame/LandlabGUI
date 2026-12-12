"""Use *installed* Python and the Start Menu launch script on an isolated CI VM."""
from __future__ import annotations

import os
from pathlib import Path
import runpy
import site
import sys
from unittest.mock import patch


def smoke(root: Path) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.chdir(root)
    site.addsitedir(str(root / "pkgs"))
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMainWindow
    from landlab import RasterModelGrid
    from landlab.components import PriorityFloodFlowRouter
    import netCDF4
    import numpy as np

    # Check native Python extensions, drainage routing and the installed UI;
    # importing only the lightweight window can miss a broken runtime.
    assert netCDF4.__version__
    grid = RasterModelGrid((5, 5))
    grid.add_field("topographic__elevation", grid.x_of_node + grid.y_of_node, at="node")
    PriorityFloodFlowRouter(grid).run_one_step()
    assert np.isfinite(grid.at_node["drainage_area"]).all()
    original_exec = QApplication.exec
    opened = False

    def check_window():
        nonlocal opened
        import app
        from app.core.version import __version__

        assert __version__ == "3.0.0" and Path(app.__file__).resolve().is_relative_to(root)
        windows = [w for w in QApplication.topLevelWidgets()
                   if isinstance(w, QMainWindow) and w.isVisible()]
        assert len(windows) == 1
        window = windows[0]
        assert window.registry.components_ready and len(window.registry.schemas) >= 80
        assert window.registry.plugins and window.preset_list.count() > 0
        opened = True
        QTimer.singleShot(150, QApplication.quit)
        return original_exec()

    with patch.object(QApplication, "exec", staticmethod(check_window)):
        try:
            runpy.run_path(str(root / "LandlabGUI.launch.pyw"), run_name="__main__")
        except SystemExit as exc:
            if exc.code:
                raise
    assert opened, "The application launcher did not create the workbench"
    print("Installed LandlabGUI 3.0.0 opened; native routing, registry, presets and plugins OK.")


if __name__ == "__main__":
    smoke(Path(sys.executable).resolve().parents[1])

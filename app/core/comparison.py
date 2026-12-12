"""Registered raster change analysis. No Qt, interpolation or area weighting."""

from __future__ import annotations

import csv
from dataclasses import dataclass
import io
import math
import os

import numpy as np


def _pair(value):
    if np.isscalar(value):
        value = (value, value)
    x, y = value
    return float(x), float(y)


@dataclass(frozen=True)
class RasterLayout:
    shape: tuple[int, int]
    spacing: tuple[float, float]
    origin: tuple[float, float]
    reference: tuple[float, float]
    units: tuple[str, str]
    source: object

    @classmethod
    def capture(cls, info: dict, size: int, grid=None, online_key=None):
        """Record real spacing/origin, not just a node count or DEM place name.

        Online DEM grids are local, with no retained geotransform. Only compare
        snapshots from the same download. Local DEMs also require the same path.
        """
        kind = info.get("type")
        p = info.get("params", {})
        if kind == "RasterModelGrid(在线DEM)":
            if online_key is None:
                return None
            source = ("online", online_key)
        elif kind == "RasterModelGrid(来自DEM)" and p.get("dem"):
            source = ("file", os.path.normcase(os.path.abspath(p["dem"])))
        elif kind == "RasterModelGrid":
            source = ("model",)
        else:
            return None
        try:
            if grid is not None:
                shape = tuple(grid.shape)
                spacing = float(grid.dx), float(grid.dy)
                origin = _pair(grid.xy_of_lower_left)
                reference = _pair(grid.xy_of_reference)
                units = tuple(grid.axis_units)
            else:
                shape = tuple(p["shape"])
                spacing = _pair(p.get("xy_spacing", 1))
                origin = _pair(p.get("xy_of_lower_left", (0, 0)))
                reference = _pair(p.get("xy_of_reference", (0, 0)))
                units = tuple(p.get("xy_axis_units", ("-", "-")))
            if (len(shape) != 2 or min(shape) <= 0 or math.prod(shape) != size
                    or min(spacing) <= 0 or not all(map(math.isfinite, spacing + origin + reference))):
                return None
            return cls(shape, spacing, origin, reference, units, source)
        except (AttributeError, KeyError, TypeError, ValueError):
            return None

    @property
    def extent(self):
        """Plot node-centered pixels, including half a cell outside outer nodes."""
        ny, nx = self.shape
        dx, dy = self.spacing
        x, y = self.origin
        return x - dx / 2, x + (nx - 0.5) * dx, y - dy / 2, y + (ny - 0.5) * dy


@dataclass
class Change:
    """A single signed difference per common finite node, including boundaries."""
    layout: RasterLayout
    a: np.ndarray
    b: np.ndarray
    delta: np.ndarray
    count: int
    mean: float
    minimum: float
    maximum: float

    @classmethod
    def between(cls, a, b):
        if a.layout is None or a.layout != b.layout:
            return None
        with np.errstate(invalid="ignore", over="ignore"):
            delta = np.subtract(b.z, a.z, dtype=float)
        mask = np.isfinite(delta)
        for snap in (a, b):
            missing = snap.grid_info.get("params", {}).get("nodata_value")
            if missing is not None:
                mask &= snap.z != missing
        delta[~mask] = np.nan
        n = int(mask.sum())
        if n == 0:
            return None
        return cls(a.layout, a.z, b.z, delta, n,
                   float(np.nanmean(delta)), float(np.nanmin(delta)), float(np.nanmax(delta)))

    def counts(self, threshold: float):
        """Counts, not areas. Both endpoints ±threshold belong to the middle."""
        up = int(np.count_nonzero(self.delta > threshold))
        down = int(np.count_nonzero(self.delta < -threshold))
        return up, down, self.count - up - down

    def csv_chunks(self, threshold, run_a, run_b, block=2048):
        """Bound memory and yield to the UI between blocks. Positions are grid-local."""
        yield (b"run_A,run_B,node_id,row_0,col_0,grid_x,grid_y,A_m,B_m,B_minus_A_m,"
               b"threshold_m,change_class\r\n")
        _, nx = self.layout.shape
        x, y = self.layout.origin
        dx, dy = self.layout.spacing
        for start in range(0, self.delta.size, block):
            buf = io.StringIO(newline="")
            writer = csv.writer(buf)
            for i in np.flatnonzero(np.isfinite(self.delta[start:start + block])) + start:
                row, col = divmod(int(i), nx)
                diff = self.delta[i]
                group = "rise" if diff > threshold else "fall" if diff < -threshold else "within"
                writer.writerow((run_a, run_b, i, row, col, x + col * dx, y + row * dy,
                                 self.a[i], self.b[i], diff, threshold, group))
            yield buf.getvalue().encode("utf-8")

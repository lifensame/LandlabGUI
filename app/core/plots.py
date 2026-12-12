"""
纯 matplotlib 绘图函数：画布面板与实验报告共用（不依赖 Qt）。
所有函数接收 Axes/Figure，按当前主题配色绘制。
"""

from __future__ import annotations

import numpy as np

from .i18n import tr


# ---------------------------------------------------------------- 字段渲染
def raster_shape(grid):
    """Only rectilinear rasters can be reshaped directly (some hex grids also have shape)."""
    shape = getattr(grid, "shape", None)
    if (shape is not None and len(shape) == 2 and hasattr(grid, "dx")
            and grid.number_of_nodes == shape[0] * shape[1]):
        return tuple(shape)
    return None


def image_extent(grid, shape):
    """Map pixel *centres* to nodes, including translated and non-square cells."""
    rows, cols = shape
    if raster_shape(grid) is not None:
        x0, y0 = getattr(grid, "xy_of_lower_left", (0.0, 0.0))
        dx, dy = grid.dx, getattr(grid, "dy", grid.dx)
    else:
        # The irregular-grid preview is sampled on a regular mesh from min to max.
        x, y = grid.x_of_node, grid.y_of_node
        x0, y0 = np.min(x), np.min(y)
        dx = np.ptp(x) / max(cols - 1, 1) or 1.0
        dy = np.ptp(y) / max(rows - 1, 1) or 1.0
    return (x0 - dx / 2, x0 + (cols - 0.5) * dx,
            y0 - dy / 2, y0 + (rows - 0.5) * dy)


def preview_nodes(grid, size=80):
    """Indices for the same nearest-neighbour preview mesh on every snapshot."""
    from scipy.spatial import cKDTree
    x, y = grid.x_of_node, grid.y_of_node
    xi = np.linspace(np.min(x), np.max(x), size)
    yi = np.linspace(np.min(y), np.max(y), size)
    targets = np.stack(np.meshgrid(xi, yi), axis=-1)
    return cKDTree(np.column_stack((x, y))).query(targets)[1]


def draw_field(ax, grid, values, cmap="terrain", colorbar_fig=None,
               vmin=None, vmax=None):
    """
    在 ax 上渲染节点字段（规则网格用 imshow，非规则网格用三角剖分）。
    colorbar_fig 传 Figure 时自动附加 colorbar；vmin/vmax 可覆盖色标范围。
    返回 mappable 或 None。
    """
    vals = np.asarray(values, dtype=float)
    finite = np.isfinite(vals)
    if not finite.any():
        ax.text(0.5, 0.5, tr("无有效数据"), transform=ax.transAxes,
                ha="center", va="center", color="gray")
        return None
    vmin = float(np.nanmin(vals[finite])) if vmin is None else float(vmin)
    vmax = float(np.nanmax(vals[finite])) if vmax is None else float(vmax)
    shape = raster_shape(grid)
    m = None
    if shape is not None:
        m = ax.imshow(vals.reshape(shape), origin="lower", cmap=cmap,
                      vmin=vmin, vmax=vmax, extent=image_extent(grid, shape),
                      interpolation="nearest")
    else:
        try:
            x, y = grid.x_of_node, grid.y_of_node
            m = ax.tricontourf(x, y, vals, levels=24, cmap=cmap, vmin=vmin, vmax=vmax)
            ax.set_aspect("equal")
        except Exception:
            ax.text(0.5, 0.5, tr("该网格类型暂不支持二维显示"), transform=ax.transAxes,
                    ha="center", va="center", color="gray")
            return None
    if colorbar_fig is not None and m is not None:
        add_colorbar(colorbar_fig, ax, m)
    return m


def add_colorbar(fig, ax, image):
    cbar = fig.colorbar(image, ax=ax, shrink=0.8)
    cbar.ax.yaxis.set_tick_params(color="#a6bec1", labelcolor="#a6bec1")
    cbar.outline.set_edgecolor("#28444d")


def draw_slope_area(ax, ws, color="#38bdf8"):
    """坡度-面积散点（对数坐标）。返回 True 表示有数据。"""
    ok = False
    if ws.has_grid and "drainage_area" in ws.at_node \
            and "topographic__elevation" in ws.at_node:
        try:
            slope = ws.grid.calc_slope_at_node()
            a = ws.at_node["drainage_area"]
            m = (a > 1e3) & np.isfinite(slope) & (slope > 0)
            if m.sum() > 10:
                ax.loglog(a[m], slope[m], ".", ms=2.0, alpha=0.45, color=color)
                ax.set_xlabel(tr("汇水面积 A (m²)"), color="#8b949e")
                ax.set_ylabel(tr("坡度 S"), color="#8b949e")
                ax.tick_params(colors="#8b949e")
                for spine in ax.spines.values():
                    spine.set_color("#2b303d")
                ax.grid(True, which="both", ls=":", color="#2b303d", alpha=0.6)
                ok = True
        except Exception:
            ok = False
    if not ok:
        ax.text(0.5, 0.5, tr("运行含汇流的组件后显示\n(阈值 A>1e3 m²)"),
                transform=ax.transAxes, ha="center", va="center", color="#8b949e")
    return ok


def slope_area_binned(ws, n_bins=24, a_min=1e3):
    """分箱坡度-面积曲线（用于参数扫描对比）。返回 (面积中位数, 坡度中位数) 或 None。"""
    if not ws.has_grid or "drainage_area" not in ws.at_node:
        return None
    try:
        slope = ws.grid.calc_slope_at_node()
        a = ws.at_node["drainage_area"]
        m = (a > a_min) & np.isfinite(slope) & (slope > 0)
        if m.sum() < 20:
            return None
        edges = np.logspace(np.log10(a_min), np.log10(a[m].max()), n_bins + 1)
        idx = np.digitize(a[m], edges) - 1
        a_med, s_med = [], []
        for b in range(n_bins):
            sel = idx == b
            if sel.sum() >= 3:
                a_med.append(np.sqrt(edges[b] * edges[b + 1]))
                s_med.append(np.median(slope[m][sel]))
        if len(a_med) < 3:
            return None
        return np.array(a_med), np.array(s_med)
    except Exception:
        return None


def draw_river_profile(ax, ws, color="#f43f5e"):
    """最长河道纵剖面（沿 flow__receiver_node 链）。返回 True 表示有数据。"""
    ok = False
    if ws.has_grid and "flow__receiver_node" in ws.at_node \
            and "topographic__elevation" in ws.at_node:
        try:
            g = ws.grid
            z = ws.at_node["topographic__elevation"]
            rec = ws.at_node["flow__receiver_node"]
            if "drainage_area" in ws.at_node:
                a = ws.at_node["drainage_area"].copy()
                if hasattr(g, "status_at_node"):
                    a[np.asarray(g.status_at_node) != 0] = -1.0
                start = int(np.argmax(a))
                path, dist, cur = [start], 0.0, start
                for _ in range(g.number_of_nodes):
                    nxt = int(rec[cur])
                    if nxt == cur:
                        break
                    dist += float(np.hypot(g.x_of_node[nxt] - g.x_of_node[cur],
                                           g.y_of_node[nxt] - g.y_of_node[cur]))
                    path.append(nxt)
                    cur = nxt
                if len(path) > 5:
                    prof = z[path]
                    s = np.linspace(0, dist, len(path))
                    ax.plot(s, prof, lw=1.8, color=color)
                    ax.fill_between(s, prof.min() - 1, prof, alpha=0.15, color=color)
                    ax.set_xlabel(tr("沿程距离 (m)"), color="#8b949e")
                    ax.set_ylabel(tr("高程 (m)"), color="#8b949e")
                    ax.tick_params(colors="#8b949e")
                    for spine in ax.spines.values():
                        spine.set_color("#2b303d")
                    ax.grid(True, ls=":", color="#2b303d", alpha=0.6)
                    ok = True
        except Exception:
            ok = False
    if not ok:
        ax.text(0.5, 0.5, "运行含汇流的组件后显示\n(最长河道纵剖面)",
                transform=ax.transAxes, ha="center", va="center", color="#8b949e")
    return ok


def sample_profile(grid, z, p0, p1, n=300):
    """沿任意两点直线采样高程。返回 (距离数组, 高程数组)。"""
    (x0, y0), (x1, y1) = p0, p1
    length = float(np.hypot(x1 - x0, y1 - y0))
    ts = np.linspace(0, 1, n)
    xs = x0 + ts * (x1 - x0)
    ys = y0 + ts * (y1 - y0)
    if raster_shape(grid) is not None:
        nodes = grid.find_nearest_node((xs, ys), mode="clip")
    else:
        # One spatial index/query instead of n full scans of all nodes.
        from scipy.spatial import cKDTree
        tree = cKDTree(np.column_stack((grid.x_of_node, grid.y_of_node)))
        _, nodes = tree.query(np.column_stack((xs, ys)))
    return ts * length, np.asarray(z)[nodes].astype(float, copy=False)


def draw_history(ax, ws):
    """平均/最大高程随步数演化。"""
    if ws.history:
        steps = [h[0] for h in ws.history]
        ax.plot(steps, [h[1] for h in ws.history], lw=1.8, color="#38bdf8", label=tr("平均高程"))
        ax.plot(steps, [h[2] for h in ws.history], lw=1.4, ls="--", color="#f43f5e", label=tr("最大高程"))
        ax.set_xlabel(tr("步数"), color="#8b949e")
        ax.set_ylabel(tr("高程 (m)"), color="#8b949e")
        ax.tick_params(colors="#8b949e")
        for spine in ax.spines.values():
            spine.set_color("#2b303d")
        ax.grid(True, ls=":", color="#2b303d", alpha=0.6)
        ax.legend(facecolor="#212530", edgecolor="#373e4d", labelcolor="#e6edf3")
    else:
        ax.text(0.5, 0.5, tr("运行模拟后显示"), transform=ax.transAxes,
                ha="center", va="center", color="#8b949e")


def draw_3d(ax, grid, z, downsample=180):
    """3D 地形曲面（规则网格降采样；非规则网格三角面）。"""
    z = np.asarray(z, dtype=float)
    shape = raster_shape(grid)
    if shape is not None:
        ny, nx = shape
        step = max(1, int(np.ceil(max(ny, nx) / downsample)))
        zz = z.reshape(shape)[::step, ::step]
        x0, y0 = getattr(grid, "xy_of_lower_left", (0.0, 0.0))
        xs = x0 + np.arange(zz.shape[1]) * step * grid.dx
        ys = y0 + np.arange(zz.shape[0]) * step * getattr(grid, "dy", grid.dx)
        X, Y = np.meshgrid(xs, ys)
        surf = ax.plot_surface(X, Y, zz, cmap="terrain", rstride=1, cstride=1,
                               linewidth=0, antialiased=True)
        ax.set_box_aspect((1, max(np.ptp(ys), 1e-12) / max(np.ptp(xs), 1e-12), 0.35))
        ax.tick_params(colors="#8b949e")
        return surf
    try:
        x, y = grid.x_of_node, grid.y_of_node
        tri = ax.plot_trisurf(x, y, z, cmap="terrain", linewidth=0, antialiased=True)
        ax.tick_params(colors="#8b949e")
        return tri
    except Exception:
        ax.text2D(0.5, 0.5, tr("该网格类型暂不支持3D显示"), transform=ax.transAxes,
                  ha="center", va="center", color="#8b949e")
        return None

"""Static figures for PDF reports (matplotlib, Agg backend – no display needed).

Colours match the web app: UHVI classes use ColorBrewer OrRd, temperatures YlOrRd,
components Okabe–Ito. Every map states its data source and that no basemap is drawn.
Each function returns PNG bytes, or None when there is nothing to draw.
"""

from __future__ import annotations

import io
import math
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import Patch

UHVI_COLORS = {"Very Low": "#fef0d9", "Low": "#fdcc8a", "Moderate": "#fc8d59", "High": "#e34a33",
               "Very High": "#b30000"}
NO_DATA = "#cbd5e1"
LST_COLOR = "#D55E00"
TEXT = "#334155"
plt.rcParams.update({"font.size": 8, "axes.edgecolor": "#cbd5e1", "axes.labelcolor": TEXT, "xtick.color": TEXT,
                     "ytick.color": TEXT, "axes.spines.top": False, "axes.spines.right": False,
                     "font.family": "DejaVu Sans"})


def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def _map_axes(gdf, width_in: float = 6.6, height_in: float = 5.0):
    fig, ax = plt.subplots(figsize=(width_in, height_in))
    minx, miny, maxx, maxy = gdf.total_bounds
    lat = (miny + maxy) / 2
    ax.set_aspect(1 / math.cos(math.radians(lat)))
    ax.set_axis_off()
    # Scale bar: a round number of km near 1/5 of the map width.
    km_per_deg = 111.32 * math.cos(math.radians(lat))
    width_km = (maxx - minx) * km_per_deg
    nice = next((v for v in (0.5, 1, 2, 5, 10, 20, 50) if v >= width_km / 6), 50)
    x0, y0 = minx + (maxx - minx) * 0.03, miny - (maxy - miny) * 0.04
    ax.plot([x0, x0 + nice / km_per_deg], [y0, y0], color=TEXT, lw=2, solid_capstyle="butt")
    ax.text(x0 + nice / km_per_deg / 2, y0 - (maxy - miny) * 0.025, f"{nice:g} km", ha="center", va="top", fontsize=7,
            color=TEXT)
    ax.annotate("N ↑", xy=(0.98, 0.98), xycoords="axes fraction", ha="right", va="top", fontsize=8, color=TEXT)
    return fig, ax


def uhvi_map(cells, boundary=None, zones=None, *, title_note: str = "") -> bytes | None:
    """Cells coloured by UHVI class; optional priority zones outlined and numbered."""
    if cells is None or cells.empty:
        return None
    fig, ax = _map_axes(cells)
    colors = [UHVI_COLORS.get(c, NO_DATA) if c else NO_DATA for c in cells["classification"]]
    cells.plot(ax=ax, color=colors, linewidth=0)
    if boundary is not None and not boundary.empty:
        boundary.boundary.plot(ax=ax, color="#1e293b", linewidth=0.8)
    if zones is not None and not zones.empty:
        zones.boundary.plot(ax=ax, color="#0f172a", linewidth=1.1)
        for _, z in zones.head(10).iterrows():
            p = z.geometry.representative_point()
            ax.text(p.x, p.y, str(int(z["rank"])), ha="center", va="center", fontsize=7, fontweight="bold",
                    color="#0f172a", bbox={"boxstyle": "circle,pad=0.2", "fc": "white", "ec": "#0f172a", "lw": 0.6})
    handles = [Patch(facecolor=c, edgecolor="#94a3b8", label=k) for k, c in UHVI_COLORS.items()]
    handles.append(Patch(facecolor=NO_DATA, edgecolor="#94a3b8", label="No data"))
    ax.legend(handles=handles, loc="lower right", fontsize=7, frameon=True, framealpha=0.9, title="UHVI class",
              title_fontsize=7)
    ax.annotate(f"UHVI per 250 m cell{title_note}. No basemap. Boundary: OpenStreetMap.", xy=(0, -0.02),
                xycoords="axes fraction", va="top", fontsize=6.5, color="#64748b")
    return _png(fig)


def value_map(cells, column: str, *, label: str, cmap: str = "YlOrRd", boundary=None) -> bytes | None:
    if cells is None or cells.empty or cells[column].notna().sum() == 0:
        return None
    fig, ax = _map_axes(cells)
    v = cells[column].astype(float)
    lo, hi = np.nanpercentile(v, [2, 98])
    if v.isna().any():
        cells[v.isna()].plot(ax=ax, color=NO_DATA, linewidth=0)
    cells[v.notna()].plot(ax=ax, column=column, cmap=cmap, vmin=lo, vmax=hi, linewidth=0, legend=True,
                          legend_kwds={"label": label, "shrink": 0.6})
    if boundary is not None and not boundary.empty:
        boundary.boundary.plot(ax=ax, color="#1e293b", linewidth=0.8)
    ax.annotate("Colour scale: city's 2nd–98th percentile. Grey = no data. No basemap.", xy=(0, -0.02),
                xycoords="axes fraction", va="top", fontsize=6.5, color="#64748b")
    return _png(fig)


def lst_ndvi_scatter(lst_vs_ndvi: dict[str, Any] | None) -> bytes | None:
    if not lst_vs_ndvi or not lst_vs_ndvi.get("points"):
        return None
    pts = lst_vs_ndvi["points"]
    x = np.array([p["ndvi"] for p in pts])
    y = np.array([p["lst"] for p in pts])
    fig, ax = plt.subplots(figsize=(3.3, 2.6))
    ax.scatter(x, y, s=3, color=LST_COLOR, alpha=0.3, linewidths=0)
    reg = lst_vs_ndvi.get("regression")
    if reg:
        xs = np.array([x.min(), x.max()])
        ax.plot(xs, reg["intercept"] + reg["slope"] * xs, color="#1e293b", lw=1.5)
        ax.set_title(f"r = {reg['r']:.2f}; {lst_vs_ndvi['lst_change_per_0_1_ndvi']:+.1f} °C per +0.1 NDVI",
                     fontsize=7.5, color=TEXT)
    ax.set_xlabel("NDVI (vegetation)")
    ax.set_ylabel("Surface temperature (°C)")
    ax.grid(color="#e2e8f0", lw=0.5)
    return _png(fig)


def population_by_class(by_class: list[dict[str, Any]] | None) -> bytes | None:
    rows = [r for r in (by_class or []) if r.get("population") is not None]
    if not rows:
        return None
    fig, ax = plt.subplots(figsize=(3.3, 2.6))
    labels = [r["class"] for r in rows]
    vals = [r["population"] for r in rows]
    bars = ax.barh(labels, vals, color=[UHVI_COLORS.get(c, NO_DATA) for c in labels], edgecolor="white")
    ax.invert_yaxis()
    for b, r in zip(bars, rows, strict=True):
        share = r.get("population_share")
        ax.text(b.get_width(), b.get_y() + b.get_height() / 2, f" {share * 100:.0f} %" if share is not None else "",
                va="center", fontsize=7, color=TEXT)
    ax.set_xlabel("Residents")
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1000:,.0f}k"))
    ax.set_xlim(0, max(vals) * 1.18)
    ax.set_title("Residents per UHVI class", fontsize=7.5, color=TEXT)
    return _png(fig)


def lst_by_builtup(bins: list[dict[str, Any]] | None) -> bytes | None:
    data = [b for b in (bins or []) if b.get("n") and b.get("mean_lst_c") is not None]
    if len(data) < 2:
        return None
    x = [(b["x0"] + b["x1"]) / 2 for b in data]
    fig, ax = plt.subplots(figsize=(3.3, 2.6))
    lo = [b["p25_lst_c"] if b["p25_lst_c"] is not None else b["mean_lst_c"] for b in data]
    hi = [b["p75_lst_c"] if b["p75_lst_c"] is not None else b["mean_lst_c"] for b in data]
    ax.fill_between(x, lo, hi, color=LST_COLOR, alpha=0.15, lw=0)
    ax.plot(x, [b["mean_lst_c"] for b in data], color=LST_COLOR, lw=2, marker="o", ms=3)
    ax.set_xlabel("Built-up share of cell (%)")
    ax.set_ylabel("Surface temperature (°C)")
    ax.set_title("Mean and middle 50 % of cells", fontsize=7.5, color=TEXT)
    ax.grid(color="#e2e8f0", lw=0.5)
    return _png(fig)


def comparison_bars(rows: list[tuple[str, float | None]], *, title: str, unit: str) -> bytes | None:
    present = [(n, v) for n, v in rows if v is not None]
    if not present:
        return None
    fig, ax = plt.subplots(figsize=(3.3, 0.35 * len(rows) + 0.9))
    names = [n for n, _ in rows]
    vals = [v if v is not None else 0 for _, v in rows]
    bars = ax.barh(names, vals, color=LST_COLOR if "°C" in unit or "km²" in unit else "#1a9850")
    ax.invert_yaxis()
    for b, (_, v) in zip(bars, rows, strict=True):
        ax.text(b.get_width(), b.get_y() + b.get_height() / 2, f" {v:,.1f}" if v is not None else " no data",
                va="center", fontsize=7, color=TEXT)
    ax.set_xlim(0, max(v for _, v in present) * 1.25)
    ax.set_title(f"{title} ({unit})", fontsize=7.5, color=TEXT)
    ax.xaxis.set_visible(False)
    ax.spines["bottom"].set_visible(False)
    return _png(fig)

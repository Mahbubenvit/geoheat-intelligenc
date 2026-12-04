"""Report generation: PDF (ReportLab + matplotlib figures) or JSON.

Report types
* ``city_summary``    – key findings, UHVI and temperature maps, charts, statistics,
                        the satellite scenes used, method and caveats, sources;
* ``city_comparison`` – indicator table and bar charts for up to six cities;
* ``action_plan``     – Climate Action Planner: priority-zone map, ranked table and
                        typical measures per zone.

Everything comes from stored results; findings sentences are computed, not written
by hand. Sample data and the scientific caveats are always stated.
"""

from __future__ import annotations

import io
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from shapely import wkb
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.gis import uhvi
from app.models import DataSource
from app.services import figures, planner, stats
from app.services.dashboard import city_dashboard
from app.services.places import ensure_city

PAGE_W = 174 * mm


def _register_fonts() -> tuple[str, str]:
    """Embed DejaVu Sans (ships with matplotlib, free licence): the PDF base fonts lack
    characters such as ² and ≥."""
    import matplotlib
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    if "DejaVu" not in pdfmetrics.getRegisteredFontNames():
        d = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        pdfmetrics.registerFont(TTFont("DejaVu", str(d / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(d / "DejaVuSans-Bold.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Oblique", str(d / "DejaVuSans-Oblique.ttf")))
        addMapping("DejaVu", 0, 0, "DejaVu")
        addMapping("DejaVu", 1, 0, "DejaVu-Bold")
        addMapping("DejaVu", 0, 1, "DejaVu-Oblique")
        addMapping("DejaVu", 1, 1, "DejaVu-Bold")
    return "DejaVu", "DejaVu-Bold"


FONT, FONT_BOLD = _register_fonts()
CAVEATS = [
    ("Land surface temperature (LST) is the satellite-measured temperature of roofs, roads and ground at about "
     "10:30 local time. It is not air temperature and not what people feel."),
    "Sentinel-2 has no thermal band; it is used for vegetation (NDVI) only.",
    ("The Urban Heat Vulnerability Index (UHVI) is an initial, unvalidated index of relative vulnerability within "
     "this city. Its weights are a judgement; it is not comparable between cities."),
    "Missing data is shown as missing, never as zero.",
]


# ----------------------------------------------------------------------------- helpers
def _fmt(v: Any, nd: int = 1) -> str:
    if v is None:
        return "no data"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.{nd}f}"
    return str(v)


def _get(d: dict | None, path: str):
    for key in path.split("."):
        if not isinstance(d, dict):
            return None
        d = d.get(key)
    return d


#: (label, path in city statistics, decimals)
ROWS = [
    ("Mean daytime LST (°C)", "heat.day.mean_lst_c"),
    ("Daytime LST vs. green areas (°C)", "heat.day.anomaly_c"),
    ("Hotspot area (km²)", "heat.day.hotspot_area_km2"),
    ("LST observation date", "heat.day.observation_date"),
    ("Mean night-time LST (°C)", "heat.night.mean_lst_c"),
    ("Mean NDVI", "vegetation.mean_ndvi", 2),
    ("Vegetated area (%)", "vegetation.vegetation_percentage"),
    ("NDVI observation date", "vegetation.observation_date"),
    ("Population in grid", "population.population_in_grid"),
    ("Population in High/Very High UHVI", "population.population_high_or_very_high_uhvi"),
    ("Population source / year", None),
    ("Mean UHVI (0–100, within-city)", "vulnerability.mean_uhvi"),
    ("UHVI model version", "vulnerability.model_version"),
    ("Green spaces (count)", "green_space.count"),
]


def _row(row: tuple) -> tuple[str, str | None, int]:
    return (row[0], row[1], row[2] if len(row) > 2 else 1)


def _value(s: dict, path: str | None):
    if path is None:
        p = s.get("population")
        return f"{p['source']} / {p['year']}" if p else None
    return _get(s, path)


class _Doc:
    """Small wrapper around ReportLab: consistent styles and building blocks."""

    def __init__(self, title: str):
        ss = getSampleStyleSheet()
        for st in ss.byName.values():
            if hasattr(st, "fontName"):
                st.fontName = FONT_BOLD if "Bold" in st.fontName or st.name.startswith(("Heading", "Title")) else FONT
        self.title = title
        self.s = {
            "title": ParagraphStyle("t", parent=ss["Title"], fontSize=18, leading=22, alignment=TA_LEFT,
                                    textColor=colors.HexColor("#0f172a")),
            "h2": ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, leading=15, spaceBefore=8, spaceAfter=4,
                                 textColor=colors.HexColor("#0f172a")),
            "h3": ParagraphStyle("h3", parent=ss["Heading3"], fontSize=10, leading=13, spaceBefore=6, spaceAfter=2),
            "body": ParagraphStyle("b", parent=ss["Normal"], fontSize=9, leading=12.5),
            "small": ParagraphStyle("s", parent=ss["Normal"], fontSize=7.5, leading=10,
                                    textColor=colors.HexColor("#475569")),
            "bullet": ParagraphStyle("bl", parent=ss["Normal"], fontSize=9, leading=12.5, leftIndent=10,
                                     bulletIndent=2),
        }
        self.story: list[Any] = []

    def p(self, txt: str, style: str = "body"):
        self.story.append(Paragraph(txt, self.s[style]))

    def bullets(self, items: list[str]):
        for it in items:
            self.story.append(Paragraph(it, self.s["bullet"], bulletText="•"))

    def space(self, h: float = 4):
        self.story.append(Spacer(1, h * mm))

    def image(self, png: bytes | None, width: float = PAGE_W, caption: str | None = None):
        if not png:
            return
        img = Image(io.BytesIO(png))
        ratio = img.imageHeight / img.imageWidth
        img.drawWidth, img.drawHeight = width, width * ratio
        block = [img] + ([Paragraph(caption, self.s["small"])] if caption else [])
        self.story.append(KeepTogether(block))

    def images_row(self, pngs: list[bytes | None]):
        imgs = []
        for png in pngs:
            if not png:
                continue
            img = Image(io.BytesIO(png))
            w = PAGE_W / 2 - 3 * mm
            img.drawWidth, img.drawHeight = w, w * img.imageHeight / img.imageWidth
            imgs.append(img)
        if imgs:
            self.story.append(Table([imgs], colWidths=[PAGE_W / 2] * len(imgs)))

    def table(self, data: list[list[Any]], col_widths: list[float] | None = None, font: float = 8):
        data = [[Paragraph(str(c), ParagraphStyle("c", fontSize=font, leading=font + 2.5,
                                                  textColor=colors.white if i == 0 else colors.HexColor("#0f172a"),
                                                  fontName=FONT_BOLD if i == 0 else FONT))
                 for c in row] for i, row in enumerate(data)]
        t = Table(data, colWidths=col_widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F2937")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F4F6")]),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#D1D5DB")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        self.story.append(t)

    def warning(self, txt: str):
        t = Table([[Paragraph(txt, self.s["body"])]], colWidths=[PAGE_W])
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FDECEA")),
                               ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#B3261E")),
                               ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 6),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        self.story += [t, Spacer(1, 4 * mm)]

    def build(self, path: Path):
        def footer(canvas, doc):
            canvas.saveState()
            canvas.setFont(FONT, 7)
            canvas.setFillColor(colors.HexColor("#64748b"))
            canvas.drawString(18 * mm, 10 * mm, f"GeoHeat Intelligence · {self.title}"[:110])
            canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
            canvas.restoreState()

        doc = SimpleDocTemplate(str(path), pagesize=A4, title=self.title, author="GeoHeat Intelligence",
                                leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm)
        doc.build(self.story, onFirstPage=footer, onLaterPages=footer)


def _sources(db: Session) -> list[dict[str, str]]:
    return [{"provider": d.provider, "dataset_name": d.dataset_name, "license": d.license}
            for d in db.scalars(select(DataSource).order_by(DataSource.provider))]


def _geo(db: Session, city_id: int):
    from app.services.exports import cells_frame, zones_frame

    cells = cells_frame(db, city_id)
    b = db.execute(text("SELECT ST_AsBinary(geometry) FROM cities WHERE id = :c"), {"c": city_id}).scalar()
    boundary = gpd.GeoDataFrame(geometry=[wkb.loads(bytes(b))], crs=4326) if b is not None else None
    zones = zones_frame(db, city_id) if not cells.empty else None
    return cells, boundary, zones


def _header(doc: _Doc, city, subtitle: str, is_sample: bool):
    doc.p(doc.title, "title")
    doc.p(f"{subtitle} · generated {datetime.now(UTC):%d %b %Y %H:%M} UTC by GeoHeat Intelligence", "small")
    doc.space(4)
    if is_sample:
        doc.warning("<b>SAMPLE DATA.</b> Values in this report are synthetic development data, not measurements. "
                    "Do not use them for decisions.")


def _closing(doc: _Doc, sources: list[dict[str, str]], extra_refs: dict[str, str] | None = None):
    doc.p("Caveats", "h2")
    doc.bullets(CAVEATS)
    if extra_refs:
        doc.p("References", "h2")
        doc.bullets(list(extra_refs.values()))
    doc.p("Data sources and licences", "h2")
    doc.bullets([f"{s['provider']} – {s['dataset_name']} ({s['license']})" for s in sources])


# ----------------------------------------------------------------------------- findings
def findings(stat: dict, dash: dict) -> list[str]:
    """Plain-language key findings computed from stored results."""
    out = []
    day = _get(stat, "heat.day")
    if day and day.get("mean_lst_c") is not None:
        s = f"Mean daytime land surface temperature was <b>{day['mean_lst_c']:.1f} °C</b> on {day['observation_date']}"
        if day.get("hotspot_area_km2") is not None:
            s += f"; <b>{day['hotspot_area_km2']:.1f} km²</b> were hotspots (hotter than the city mean + 1σ)"
        out.append(s + ".")
    night = _get(stat, "heat.night")
    if night and night.get("mean_lst_c") is not None:
        out.append(f"At night (MODIS, 1 km) surfaces averaged {night['mean_lst_c']:.1f} °C on {night['observation_date']}.")
    rel = dash.get("lst_vs_ndvi") or {}
    if rel.get("regression") and rel.get("lst_change_per_0_1_ndvi") is not None:
        r = rel["regression"]
        out.append(f"Greener cells were cooler: +0.1 NDVI went with <b>{rel['lst_change_per_0_1_ndvi']:+.1f} °C</b> "
                   f"surface temperature across {r['n']:,} cells (r = {r['r']:.2f}). This is an association, not a "
                   "measured effect of planting.")
    bins = [b for b in (dash.get("lst_by_builtup") or []) if b.get("n") and b.get("mean_lst_c") is not None]
    if len(bins) >= 2:
        lo, hi = bins[0], bins[-1]
        out.append(f"Cells {hi['x0']}–{hi['x1']} % built-up averaged {hi['mean_lst_c']:.1f} °C against "
                   f"{lo['mean_lst_c']:.1f} °C at {lo['x0']}–{lo['x1']} %.")
    total = dash.get("population_total")
    hv = sum(c["population"] or 0 for c in dash.get("by_class") or [] if c["class"] in ("High", "Very High"))
    if total:
        out.append(f"<b>{hv:,.0f}</b> residents ({hv / total * 100:.0f} %) live in High or Very High UHVI cells "
                   f"(class breaks: {dash['run']['classification_method'].replace('_', ' ')}).")
    drv = sorted(dash.get("drivers") or [], key=lambda d: -d["cells"])
    if drv and drv[0]["cells"]:
        tot = sum(d["cells"] for d in drv)
        out.append(f"The main driver of the index is <b>{drv[0]['name'].lower()}</b> in {drv[0]['cells'] / tot * 100:.0f} % "
                   "of scored cells.")
    if dash.get("run", {}).get("sensitivity_tested"):
        out.append("The weight sensitivity test was run; see the class robustness per cell in the data export.")
    return out


# ----------------------------------------------------------------------------- report types
def build_city_summary(db: Session, city_id: int, path: Path, title: str) -> dict[str, Any]:
    city = ensure_city(db, city_id)
    stat = stats.city_statistics(db, city_id)
    dash = city_dashboard(db, city_id)
    run = dash.get("run")
    doc = _Doc(title)
    _header(doc, city, f"{city.name} ({stat['country_iso']})", stat["contains_sample_data"])
    doc.p("Key findings", "h2")
    f = findings(stat, dash) if run else []
    doc.bullets(f or ["No vulnerability index has been computed for this city yet."])
    if run:
        w = " + ".join(f"{v}·{k}" for k, v in run["weights"].items() if v)
        doc.p(f"UHVI {run['model_version']} = {w} ({', '.join(f'{k} = {v.lower()}' for k, v in uhvi.COMPONENT_NAMES.items() if run['weights'].get(k))}); "
              f"{run['scored_units']:,} of {run['units']:,} cells scored; computed {run['analysis_date'][:10]}.", "small")
        cells, boundary, zones = _geo(db, city_id)
        doc.p("Heat vulnerability", "h2")
        doc.image(figures.uhvi_map(cells, boundary, zones, title_note=" with the 10 highest-priority zones numbered"),
                  caption="Numbered outlines: priority zones of the Climate Action Planner (see the action plan report).")
        doc.story.append(PageBreak())
        doc.p("Land surface temperature", "h2")
        doc.image(figures.value_map(cells, "lst_day_c", label="Surface temperature (°C)", boundary=boundary))
        doc.images_row([figures.lst_ndvi_scatter(dash.get("lst_vs_ndvi")), figures.lst_by_builtup(dash.get("lst_by_builtup"))])
        doc.images_row([figures.population_by_class(dash.get("by_class"))])
    doc.p("Indicators", "h2")
    doc.table([["Indicator", "Value"]] + [[label, _fmt(_value(stat, path), nd)] for label, path, nd in map(_row, ROWS)],
              col_widths=[90 * mm, 84 * mm])
    ts = dash["timeseries"]
    if ts["temperature"] or ts["vegetation"]:
        doc.p("Satellite scenes", "h2")
        rows = [["Date", "Sensor", "Measure", "Mean", "Min–max", "Valid pixels"]]
        for t in ts["temperature"]:
            rows.append([t["date"], f"{t['sensor']} {t['time_of_day']}", "LST °C", _fmt(t["mean_c"]),
                         f"{_fmt(t['min_c'])}–{_fmt(t['max_c'])}",
                         "–" if t["valid_pixel_fraction"] is None else f"{t['valid_pixel_fraction'] * 100:.0f} %"])
        for v in ts["vegetation"]:
            rows.append([v["date"], v["sensor"] or "", "NDVI", _fmt(v["mean_ndvi"], 3), "",
                         "–" if v["valid_pixel_fraction"] is None else f"{v['valid_pixel_fraction'] * 100:.0f} %"])
        doc.table(rows, col_widths=[24 * mm, 40 * mm, 22 * mm, 22 * mm, 36 * mm, 30 * mm])
        doc.p("Valid pixels: share of the city that was cloud-free and passed quality checks.", "small")
    doc.p("Method in brief", "h2")
    doc.p("Landsat 8/9 surface temperature (cloud-masked with QA_PIXEL), Sentinel-2 NDVI (SCL-masked, water "
          "excluded), WorldPop population and ESA WorldCover built-up share are resampled onto a 250 m grid in "
          "the city's UTM zone. H, P and G are scaled to 0–100 between the city's 2nd and 98th percentile; B is the "
          "built-up share. Full method: docs/methodology.md.")
    _closing(doc, _sources(db))
    doc.build(path)
    return {"contains_sample_data": stat["contains_sample_data"], "findings": f}


def build_action_plan(db: Session, city_id: int, path: Path, title: str) -> dict[str, Any]:
    city = ensure_city(db, city_id)
    stat = stats.city_statistics(db, city_id)
    fc = planner.priority_zones(db, city_id, limit=20)
    meta = fc["metadata"]
    doc = _Doc(title)
    _header(doc, city, f"{city.name} ({stat['country_iso']}) · Climate Action Planner",
            bool(meta.get("run") and meta["run"]["is_sample"]))
    if not fc["features"]:
        doc.p("No priority zones: no UHVI run, or no contiguous group of highly vulnerable cells.")
        _closing(doc, _sources(db))
        doc.build(path)
        return {"contains_sample_data": stat["contains_sample_data"], "zones": 0}
    doc.p("How the zones were found", "h2")
    doc.p(f"A priority zone is a contiguous group of grid cells in the <b>{meta['selection']}</b> "
          f"(UHVI ≥ {meta['uhvi_threshold']}) with at least {meta['min_cells']} cells. Zones are ranked by "
          f"<b>vulnerability-weighted residents</b> (Σ residents × UHVI / 100). {meta['zones_total']} zones hold "
          f"{_fmt(meta['population_in_zones'])} residents on {_fmt(meta['area_in_zones_km2'], 1)} km².")
    doc.p(meta["caveat"], "small")
    cells, boundary, zones = _geo(db, city_id)
    doc.image(figures.uhvi_map(cells, boundary, zones, title_note=", priority zones numbered by rank"))
    doc.p("Ranked zones", "h2")
    rows = [["#", "Area km²", "Residents", "Mean UHVI", "LST °C", "NDVI", "Built-up %", "Main driver"]]
    for f in fc["features"][:15]:
        p = f["properties"]
        rows.append([p["rank"], _fmt(p["area_km2"], 2), _fmt(p["population"], 0), _fmt(p["mean_uhvi"]),
                     _fmt(p["mean_lst_c"]), _fmt(p["mean_ndvi"], 2), _fmt(p["mean_builtup_pct"], 0),
                     p["driver_name"] or "–"])
    doc.table(rows, col_widths=[10 * mm, 20 * mm, 22 * mm, 20 * mm, 18 * mm, 16 * mm, 20 * mm, 48 * mm])
    doc.story.append(PageBreak())
    doc.p("Typical measures for the top zones", "h2")
    doc.p("Measures follow each zone's main driver. They are options to examine with local knowledge – this "
          "analysis does not estimate their cooling effect, cost or feasibility.", "small")
    for f in fc["features"][:5]:
        p = f["properties"]
        shares = ", ".join(f"{uhvi.COMPONENT_NAMES[k].lower()} {v * 100:.0f} %" for k, v in
                           sorted(p["driver_shares"].items(), key=lambda kv: -kv[1]))
        doc.story.append(KeepTogether([
            Paragraph(f"Zone {p['rank']} · {_fmt(p['area_km2'], 2)} km² · {_fmt(p['population'], 0)} residents · "
                      f"centre {p['lat']:.4f}° N, {p['lon']:.4f}° E", doc.s["h3"]),
            Paragraph(f"Mean surface temperature {_fmt(p['mean_lst_c'])} °C, NDVI {_fmt(p['mean_ndvi'], 2)}, "
                      f"{_fmt(p['mean_builtup_pct'], 0)} % built-up. Share of the index: {shares}.", doc.s["body"]),
            *[Paragraph(f"<b>{m['title']}</b> – {m['detail']} <font color='#64748b'>({uhvi.COMPONENT_NAMES[m['driver']]})</font>",
                        doc.s["bullet"], bulletText="•") for m in p["measures"]],
        ]))
    _closing(doc, _sources(db), meta["references"])
    doc.build(path)
    return {"contains_sample_data": stat["contains_sample_data"], "zones": meta["zones_total"]}


def build_comparison(db: Session, city_ids: list[int], path: Path, title: str) -> dict[str, Any]:
    summaries = [stats.city_statistics(db, i) for i in city_ids]
    doc = _Doc(title)
    doc.p(title, "title")
    doc.p(f"Generated {datetime.now(UTC):%d %b %Y %H:%M} UTC by GeoHeat Intelligence", "small")
    doc.space(4)
    if any(s["contains_sample_data"] for s in summaries):
        doc.warning("<b>SAMPLE DATA.</b> Some values below are synthetic development data, not measurements. "
                    "Do not use for decisions.")
    header = ["Indicator"] + [f"{s['city_name']} ({s['country_iso']})" for s in summaries]
    doc.table([header] + [[label] + [_fmt(_value(s, p), nd) for s in summaries] for label, p, nd in map(_row, ROWS)],
              col_widths=[62 * mm] + [(112 * mm) / len(summaries)] * len(summaries))
    doc.space(4)
    names = [s["city_name"] for s in summaries]
    doc.images_row([
        figures.comparison_bars(list(zip(names, [_get(s, "heat.day.mean_lst_c") for s in summaries], strict=True)),
                                title="Mean daytime LST", unit="°C"),
        figures.comparison_bars(list(zip(names, [_get(s, "vegetation.vegetation_percentage") for s in summaries],
                                         strict=True)), title="Vegetated land", unit="%"),
    ])
    doc.p("Scenes from different dates and seasons are not directly comparable; the UHVI is relative within each "
          "city and is therefore not compared.", "small")
    doc.p("Notes", "h2")
    doc.bullets([f"<b>{s['city_name']}:</b> {n}" for s in summaries for n in s["notes"]] or ["None."])
    _closing(doc, _sources(db))
    doc.build(path)
    return {"contains_sample_data": any(s["contains_sample_data"] for s in summaries)}


def _json_payload(db: Session, report_type: str, city_ids: list[int], title: str) -> dict[str, Any]:
    base = {"title": title, "report_type": report_type, "generated_at": datetime.now(UTC).isoformat(),
            "caveats": CAVEATS, "data_sources": _sources(db)}
    if report_type == "action_plan":
        return {**base, "priority_zones": planner.priority_zones(db, city_ids[0], limit=20)}
    if report_type == "city_summary":
        stat = stats.city_statistics(db, city_ids[0])
        dash = city_dashboard(db, city_ids[0])
        return {**base, "city": stat, "findings": findings(stat, dash) if dash.get("run") else [],
                "dashboard": {k: v for k, v in dash.items() if k != "lst_vs_ndvi"}}
    return {**base, "cities": [stats.city_statistics(db, i) for i in city_ids]}


def generate(db: Session, report_type: str, fmt: str, title: str, city_ids: list[int]) -> tuple[Path, dict[str, Any]]:
    """Write the report file; return (path, info for the report row's parameters)."""
    out_dir = get_settings().report_storage_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{uuid.uuid4().hex}.{fmt}"
    if fmt == "json":
        payload = _json_payload(db, report_type, city_ids, title)
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        sample = (payload.get("city") or {}).get("contains_sample_data") or any(
            c.get("contains_sample_data") for c in payload.get("cities", []))
        return path, {"contains_sample_data": bool(sample)}
    if report_type == "city_summary":
        return path, build_city_summary(db, city_ids[0], path, title)
    if report_type == "action_plan":
        return path, build_action_plan(db, city_ids[0], path, title)
    return path, build_comparison(db, city_ids, path, title)

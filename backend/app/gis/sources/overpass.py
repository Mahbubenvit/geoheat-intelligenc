"""Green spaces from OpenStreetMap via the Overpass API.

Ways and multipolygon relations are assembled into polygons (with holes),
clipped to the city boundary and mapped to the ``green_spaces.green_space_type``
vocabulary. Data © OpenStreetMap contributors, ODbL 1.0.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

import httpx
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import linemerge, polygonize, unary_union
from shapely.validation import make_valid

from app.core.config import get_settings
from app.gis.sources.http import SourceError, cached_json
from app.gis.sources.nominatim import AREA_RANGE_KM2, Boundary
from app.services.geo import geodesic_area_km2

MIN_AREA_M2 = 50.0

#: (key, value) → green_space_type. Order matters: the first matching tag wins.
TAG_MAP: list[tuple[str, str, str]] = [
    ("leisure", "park", "park"), ("leisure", "garden", "garden"), ("leisure", "playground", "playground"),
    ("leisure", "nature_reserve", "nature_reserve"), ("leisure", "recreation_ground", "recreation_ground"),
    ("landuse", "forest", "forest"), ("natural", "wood", "forest"),
    ("landuse", "meadow", "meadow"), ("landuse", "grass", "grassland"), ("natural", "grassland", "grassland"),
    ("landuse", "cemetery", "cemetery"), ("amenity", "grave_yard", "cemetery"),
    ("landuse", "allotments", "allotment"), ("landuse", "recreation_ground", "recreation_ground"),
    ("landuse", "village_green", "park"), ("natural", "scrub", "other"), ("natural", "heath", "other"),
]
PUBLIC_TYPES = {"park", "playground", "recreation_ground", "nature_reserve"}


@dataclass
class GreenFeature:
    osm_id: str
    name: str | None
    green_space_type: str
    is_public: bool | None
    geometry: MultiPolygon
    area_m2: float


def build_query(bbox: tuple[float, float, float, float], timeout: int = 180) -> str:
    """Overpass QL for all mapped green-space tags inside (west, south, east, north)."""
    w, s, e, n = bbox
    box = f"({s:.6f},{w:.6f},{n:.6f},{e:.6f})"
    by_key: dict[str, list[str]] = {}
    for key, value, _ in TAG_MAP:
        by_key.setdefault(key, []).append(value)
    clauses = []
    for key, values in by_key.items():
        regex = "^(" + "|".join(sorted(set(values))) + ")$"
        clauses += [f'way["{key}"~"{regex}"]{box};', f'relation["{key}"~"{regex}"]["type"="multipolygon"]{box};']
    return f"[out:json][timeout:{timeout}];(" + "".join(clauses) + ");out geom;"


def classify(tags: dict) -> str | None:
    for key, value, kind in TAG_MAP:
        if tags.get(key) == value:
            return kind
    return None


def _is_public(kind: str, tags: dict) -> bool | None:
    access = tags.get("access")
    if access in ("private", "no", "customers", "permissive_private"):
        return False
    if access in ("yes", "public", "permissive"):
        return True
    return True if kind in PUBLIC_TYPES else None


def _ring(coords: list[dict]) -> LineString | None:
    pts = [(c["lon"], c["lat"]) for c in coords if c]
    return LineString(pts) if len(pts) >= 2 else None


def element_geometry(el: dict):
    """Polygon(s) for an Overpass ``out geom`` way or multipolygon relation."""
    if el["type"] == "way":
        pts = [(c["lon"], c["lat"]) for c in el.get("geometry") or []]
        if len(pts) >= 4 and pts[0] == pts[-1]:
            return Polygon(pts)
        return None
    if el["type"] == "relation":
        outer, inner = [], []
        for m in el.get("members", []):
            if m.get("type") != "way" or not m.get("geometry"):
                continue
            line = _ring(m["geometry"])
            if line is not None:
                (inner if m.get("role") == "inner" else outer).append(line)
        outer_polys = list(polygonize(linemerge(outer))) if outer else []
        if not outer_polys:
            return None
        area = unary_union(outer_polys)
        if inner:
            holes = list(polygonize(linemerge(inner)))
            if holes:
                area = area.difference(unary_union(holes))
        return area
    return None


def _as_multipolygon(geom) -> MultiPolygon | None:
    if geom is None or geom.is_empty:
        return None
    geom = make_valid(geom) if not geom.is_valid else geom
    polys = [p for g in getattr(geom, "geoms", [geom]) for p in getattr(g, "geoms", [g]) if isinstance(p, Polygon)]
    return MultiPolygon(polys) if polys else None


def parse_elements(payload: dict, boundary: MultiPolygon) -> list[GreenFeature]:
    out: list[GreenFeature] = []
    seen: set[str] = set()
    for el in payload.get("elements", []):
        tags = el.get("tags") or {}
        kind = classify(tags)
        if not kind:
            continue
        osm_id = f"{el['type']}/{el['id']}"
        if osm_id in seen:
            continue
        geom = _as_multipolygon(element_geometry(el))
        if geom is None or not geom.intersects(boundary):
            continue
        clipped = _as_multipolygon(geom.intersection(boundary))
        if clipped is None:
            continue
        area_m2 = geodesic_area_km2(clipped) * 1e6
        if area_m2 < MIN_AREA_M2:
            continue
        seen.add(osm_id)
        out.append(GreenFeature(osm_id=osm_id, name=tags.get("name"), green_space_type=kind,
                                is_public=_is_public(kind, tags), geometry=clipped, area_m2=area_m2))
    return out


def fetch_green_spaces(client: httpx.Client, boundary: MultiPolygon) -> list[GreenFeature]:
    query = build_query(boundary.bounds)
    payload = cached_json(client, "POST", get_settings().overpass_url, namespace="overpass", data={"data": query})
    if "elements" not in payload:
        raise SourceError(f"Overpass returned no elements: {str(payload.get('remark', ''))[:200]}")
    if payload.get("remark") and "runtime error" in payload["remark"]:
        raise SourceError(f"Overpass error: {payload['remark'][:200]}")
    return parse_elements(payload, boundary)


# ----------------------------------------------------------------------------- boundary fallback
def _norm(name: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c)).strip()


def _names(tags: dict) -> set[str]:
    keys = [k for k in tags if k == "name" or k.startswith(("name:", "official_name", "alt_name", "int_name"))]
    return {_norm(tags[k]) for k in keys if tags.get(k)}


def fetch_boundary_at(client: httpx.Client, *, name: str, lat: float, lon: float) -> Boundary:
    """Administrative boundary containing (lat, lon) whose name matches ``name``.

    Fallback for Nominatim: needs no geocoding because the gazetteer point is known.
    1) list admin relations containing the point (tags only – small);
    2) fetch the geometry of the most local relation with a matching name.
    """
    url = get_settings().overpass_url
    q_tags = (f"[out:json][timeout:60];is_in({lat:.6f},{lon:.6f})->.a;"
              'rel(pivot.a)["boundary"="administrative"];out tags;')
    rels = cached_json(client, "POST", url, namespace="overpass", data={"data": q_tags}).get("elements", [])
    want = _norm(name)
    matches = [r for r in rels if want in _names(r.get("tags") or {})]
    if not matches:
        seen = sorted({(r.get("tags") or {}).get("name", "?") for r in rels})
        raise SourceError(f"no administrative area named '{name}' contains the city point (found: {seen[:8]})")

    def level(r: dict) -> int:
        try:
            return int((r.get("tags") or {}).get("admin_level", 0))
        except ValueError:
            return 0
    best = max(matches, key=level)  # most local (e.g. the city, not a same-named district)
    q_geom = f"[out:json][timeout:120];rel({best['id']});out geom;"
    payload = cached_json(client, "POST", url, namespace="overpass", data={"data": q_geom})
    el = next((e for e in payload.get("elements", []) if e.get("type") == "relation"), None)
    geom = _as_multipolygon(element_geometry(el)) if el else None
    if geom is None:
        raise SourceError(f"relation {best['id']} has no usable polygon")
    area = geodesic_area_km2(geom)
    if not geom.contains(Point(lon, lat)) or not AREA_RANGE_KM2[0] <= area <= AREA_RANGE_KM2[1]:
        raise SourceError(f"relation {best['id']} is implausible ({area:.0f} km² or not containing the city)")
    tags = best.get("tags") or {}
    return Boundary(geometry=geom, osm_type="relation", osm_id=int(best["id"]),
                    display_name=f"{tags.get('name', name)} (admin_level {tags.get('admin_level', '?')})",
                    area_km2=area, place_rank=None,
                    source_url=f"https://www.openstreetmap.org/relation/{best['id']}")

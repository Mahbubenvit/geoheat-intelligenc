"""GeoJSON output helpers and validation of uploaded spatial files."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from pyproj import Geod
from shapely import force_2d
from shapely.geometry import MultiPolygon, Point, Polygon, shape
from shapely.validation import explain_validity, make_valid
from sqlalchemy import func

from app.core.errors import AppError

GEOD = Geod(ellps="WGS84")
COORD_PRECISION = 6  # ≈ 0.1 m at the equator – plenty for 10–1000 m rasters
MAX_DISTANCE_FROM_CITY_KM = 100.0
ACCEPTED_CRS = {
    "urn:ogc:def:crs:OGC:1.3:CRS84", "urn:ogc:def:crs:OGC::CRS84",
    "EPSG:4326", "urn:ogc:def:crs:EPSG::4326",
}


def geojson_expr(column, simplify_deg: float | None = None):
    """SQL expression returning the column as a GeoJSON string (optionally simplified,
    topology-preserving)."""
    geom = func.ST_SimplifyPreserveTopology(column, simplify_deg) if simplify_deg else column
    return func.ST_AsGeoJSON(geom, COORD_PRECISION)


def load_geojson(value: str | None) -> dict[str, Any] | None:
    return json.loads(value) if value else None


def geodesic_area_km2(geom) -> float:
    return abs(GEOD.geometry_area_perimeter(geom)[0]) / 1e6


def geodesic_distance_km(a: Point, b: Point) -> float:
    return GEOD.inv(a.x, a.y, b.x, b.y)[2] / 1000.0


# ----------------------------------------------------------------------------- uploads
@dataclass
class ParsedArea:
    name: str
    geometry: MultiPolygon
    area_km2: float


@dataclass
class UploadResult:
    areas: list[ParsedArea] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _features(doc: dict) -> list[dict]:
    kind = doc.get("type")
    if kind == "FeatureCollection":
        feats = doc.get("features")
        if not isinstance(feats, list):
            raise AppError(422, "invalid_geojson", "FeatureCollection.features must be a list")
        return feats
    if kind == "Feature":
        return [doc]
    if kind in ("Polygon", "MultiPolygon"):
        return [{"type": "Feature", "geometry": doc, "properties": {}}]
    raise AppError(422, "invalid_geojson",
                   "Expected a GeoJSON FeatureCollection, Feature, Polygon or MultiPolygon")


def parse_area_upload(
    raw: bytes, *, city_point: Point, city_boundary=None, max_features: int, max_area_km2: float
) -> UploadResult:
    """Validate an uploaded GeoJSON file of polygons for a city.

    Rules: RFC 7946 (WGS 84 lon/lat), polygons only, valid or repairable,
    each ≤ max_area_km2, and located in/near the city. Errors are collected per
    feature and returned together.
    """
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AppError(422, "invalid_geojson", f"File is not valid UTF-8 JSON: {exc}") from None
    if not isinstance(doc, dict):
        raise AppError(422, "invalid_geojson", "GeoJSON root must be an object")

    crs_name = (doc.get("crs") or {}).get("properties", {}).get("name") if isinstance(doc.get("crs"), dict) else None
    if crs_name and crs_name not in ACCEPTED_CRS:
        raise AppError(422, "unsupported_crs",
                       f"CRS '{crs_name}' is not supported; reproject to WGS 84 (EPSG:4326) lon/lat")

    feats = _features(doc)
    if not feats:
        raise AppError(422, "invalid_geojson", "No features found")
    if len(feats) > max_features:
        raise AppError(413, "too_many_features", f"{len(feats)} features exceeds the limit of {max_features}")

    result, errors, names = UploadResult(), [], set()
    for i, feat in enumerate(feats):
        label = f"feature[{i}]"
        try:
            props = feat.get("properties") or {}
            name = str(props.get("name") or props.get("NAME") or f"Area {i + 1}").strip()[:200] or f"Area {i + 1}"
            label = f"feature[{i}] '{name}'"
            if name in names:
                raise ValueError("duplicate name within upload")
            gj = feat.get("geometry")
            if not gj:
                raise ValueError("missing geometry")
            geom = force_2d(shape(gj))
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            errors.append(f"{label}: {exc}")
            continue

        if not isinstance(geom, Polygon | MultiPolygon):
            errors.append(f"{label}: geometry type {geom.geom_type} not allowed (Polygon/MultiPolygon only)")
            continue
        minx, miny, maxx, maxy = geom.bounds
        if not (-180 <= minx <= maxx <= 180 and -90 <= miny <= maxy <= 90):
            errors.append(f"{label}: coordinates outside lon/lat range – is the file in a projected CRS? "
                          "Reproject to EPSG:4326")
            continue
        if not geom.is_valid:
            reason = explain_validity(geom)
            fixed = make_valid(geom)
            polys = [g for g in getattr(fixed, "geoms", [fixed]) if isinstance(g, Polygon | MultiPolygon)]
            flat = [p for g in polys for p in getattr(g, "geoms", [g])]
            if not flat:
                errors.append(f"{label}: invalid geometry ({reason}) and could not be repaired")
                continue
            geom = MultiPolygon(flat)
            result.warnings.append(f"{label}: invalid geometry ({reason}) was repaired with make_valid")
        geom = geom if isinstance(geom, MultiPolygon) else MultiPolygon([geom])

        area = geodesic_area_km2(geom)
        if area <= 0:
            errors.append(f"{label}: zero area")
            continue
        if area > max_area_km2:
            errors.append(f"{label}: area {area:.1f} km² exceeds limit of {max_area_km2:.0f} km²")
            continue

        if city_boundary is not None:
            if not geom.intersects(city_boundary):
                errors.append(f"{label}: does not intersect the city boundary")
                continue
        else:
            dist = geodesic_distance_km(geom.representative_point(), city_point)
            if dist > MAX_DISTANCE_FROM_CITY_KM:
                errors.append(f"{label}: {dist:.0f} km from the city centre "
                              f"(max {MAX_DISTANCE_FROM_CITY_KM:.0f} km) – wrong city or swapped lat/lon?")
                continue
        names.add(name)
        result.areas.append(ParsedArea(name=name, geometry=geom, area_km2=area))

    if errors:
        raise AppError(422, "invalid_features", f"{len(errors)} feature(s) rejected; nothing was saved",
                       details=errors)
    return result

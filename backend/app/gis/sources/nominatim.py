"""Administrative city boundaries from OpenStreetMap via Nominatim.

Policy (operations.osmfoundation.org/policies/nominatim): ≤ 1 request/s, an
identifying User-Agent, and caching – all handled by ``http.cached_json``.
Data © OpenStreetMap contributors, ODbL 1.0.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx
from shapely.geometry import MultiPolygon, Point, Polygon, shape
from shapely.validation import make_valid

from app.core.config import get_settings
from app.gis.sources.http import SourceError, cached_json
from app.services.geo import geodesic_area_km2, geodesic_distance_km

MAX_CENTROID_DISTANCE_KM = 25.0
AREA_RANGE_KM2 = (1.0, 20_000.0)


@dataclass
class Boundary:
    geometry: MultiPolygon
    osm_type: str
    osm_id: int
    display_name: str
    area_km2: float
    place_rank: int | None
    source_url: str


def _to_multipolygon(geom) -> MultiPolygon | None:
    geom = make_valid(geom) if not geom.is_valid else geom
    parts = [g for g in getattr(geom, "geoms", [geom]) if isinstance(g, Polygon | MultiPolygon)]
    polys = [p for g in parts for p in getattr(g, "geoms", [g])]
    return MultiPolygon(polys) if polys else None


def fetch_boundary(client: httpx.Client, *, name: str, country: str, lat: float, lon: float) -> Boundary:
    """Find the administrative boundary of ``name`` that contains (or is near) the
    gazetteer point. Rejects implausible matches instead of guessing."""
    base = get_settings().nominatim_url.rstrip("/")
    params = {"q": f"{name}, {country}", "format": "jsonv2", "polygon_geojson": 1,
              "polygon_threshold": 0.0001, "limit": 10}
    results = cached_json(client, "GET", f"{base}/search", namespace="nominatim", params=params)
    if not isinstance(results, list) or not results:
        raise SourceError(f"Nominatim found nothing for '{name}, {country}'")

    point = Point(lon, lat)
    candidates: list[tuple[float, Boundary]] = []
    for r in results:
        gj = r.get("geojson") or {}
        if gj.get("type") not in ("Polygon", "MultiPolygon"):
            continue
        geom = _to_multipolygon(shape(gj))
        if geom is None:
            continue
        area = geodesic_area_km2(geom)
        if not AREA_RANGE_KM2[0] <= area <= AREA_RANGE_KM2[1]:
            continue
        contains = geom.contains(point)
        dist = 0.0 if contains else geodesic_distance_km(geom.representative_point(), point)
        if dist > MAX_CENTROID_DISTANCE_KM:
            continue
        admin = r.get("category") == "boundary" and r.get("type") == "administrative"
        # Rank: containing the city point, administrative boundary, then city-level place_rank (~16).
        score = (0 if contains else 100 + dist) + (0 if admin else 50) + abs((r.get("place_rank") or 16) - 16)
        candidates.append((score, Boundary(
            geometry=geom, osm_type=r.get("osm_type", ""), osm_id=int(r.get("osm_id", 0)),
            display_name=r.get("display_name", name), area_km2=area, place_rank=r.get("place_rank"),
            source_url=f"https://www.openstreetmap.org/{r.get('osm_type', 'relation')}/{r.get('osm_id', '')}",
        )))
    if not candidates:
        raise SourceError(
            f"No plausible boundary polygon for '{name}, {country}' near ({lat:.3f}, {lon:.3f}); "
            "results were points, too far away or of implausible size"
        )
    return min(candidates, key=lambda c: c[0])[1]

"""Offline stand-ins for Nominatim, Overpass, WorldPop and a STAC API.

Responses mirror the real services' JSON shapes; rasters are small synthetic
GeoTIFFs in the real products' projections (UTM 33N for Landsat/Sentinel-2,
EPSG:4326 for MODIS/WorldCover/WorldPop) so clipping is exercised for real.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import numpy as np
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import Polygon, box, mapping

# A simplified "Dresden" boundary containing the Natural Earth point (13.750, 51.050).
DRESDEN = Polygon([(13.58, 51.00), (13.70, 50.97), (13.90, 50.99), (13.97, 51.08),
                   (13.85, 51.18), (13.65, 51.16), (13.58, 51.08), (13.58, 51.00)])
FAR_AWAY = box(-84.40, 40.10, -84.30, 40.15)  # a "Dresden" in Ohio – must be rejected


def nominatim_payload() -> list[dict]:
    return [
        {"osm_type": "node", "osm_id": 1, "category": "place", "type": "city", "place_rank": 16,
         "display_name": "Dresden (point)", "geojson": {"type": "Point", "coordinates": [13.74, 51.05]}},
        {"osm_type": "relation", "osm_id": 2, "category": "boundary", "type": "administrative", "place_rank": 16,
         "display_name": "Dresden, Ohio", "geojson": mapping(FAR_AWAY)},
        {"osm_type": "relation", "osm_id": 191645, "category": "boundary", "type": "administrative", "place_rank": 16,
         "display_name": "Dresden, Sachsen, Deutschland", "geojson": mapping(DRESDEN)},
    ]


def _geom(coords):
    return [{"lat": y, "lon": x} for x, y in coords]


def overpass_payload() -> dict:
    park = list(box(13.75, 51.03, 13.78, 51.045).exterior.coords)
    forest_outer = list(box(13.86, 51.10, 14.10, 51.20).exterior.coords)  # partly outside the city
    allot = list(box(13.70, 51.06, 13.71, 51.065).exterior.coords)
    outer = list(box(13.62, 51.02, 13.66, 51.05).exterior.coords)
    hole = list(box(13.63, 51.03, 13.64, 51.04).exterior.coords)
    tiny = list(box(13.72, 51.07, 13.72005, 51.07003).exterior.coords)
    return {"elements": [
        {"type": "way", "id": 10, "tags": {"leisure": "park", "name": "Großer Garten"}, "geometry": _geom(park)},
        {"type": "way", "id": 11, "tags": {"landuse": "forest", "name": "Dresdner Heide"}, "geometry": _geom(forest_outer)},
        {"type": "way", "id": 12, "tags": {"landuse": "allotments", "access": "private"}, "geometry": _geom(allot)},
        {"type": "way", "id": 13, "tags": {"leisure": "park"}, "geometry": _geom(park[:3])},           # not closed
        {"type": "way", "id": 14, "tags": {"building": "yes"}, "geometry": _geom(park)},              # not green
        {"type": "way", "id": 15, "tags": {"leisure": "garden"}, "geometry": _geom(tiny)},            # < 50 m²
        {"type": "relation", "id": 20, "tags": {"type": "multipolygon", "natural": "wood", "name": "Wald mit Lichtung"},
         "members": [
             {"type": "way", "ref": 201, "role": "outer", "geometry": _geom(outer[:3])},
             {"type": "way", "ref": 202, "role": "outer", "geometry": _geom(outer[2:])},
             {"type": "way", "ref": 203, "role": "inner", "geometry": _geom(hole)},
         ]},
    ]}


def worldpop_payload(url: str) -> dict:
    return {"data": [
        {"popyear": "2019", "title": "Germany 2019", "files": ["ftp://ftp.worldpop.org.uk/GIS/x/deu_ppp_2019.tif"]},
        {"popyear": "2020", "title": "Germany 2020", "doi": "10.5258/SOTON/WP00660",
         "citation": "WorldPop (www.worldpop.org)", "license": "CC BY 4.0", "files": [url]},
    ]}


def mock_transport(*, nominatim: object = None, overpass: object = None, worldpop: object = None,
                   files: object = None, calls: list | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        host = request.url.host
        body = {"nominatim.openstreetmap.org": nominatim, "overpass-api.de": overpass,
                "www.worldpop.org": worldpop, "data.worldpop.org": files}.get(host)
        if body is None:
            return httpx.Response(404, json={"error": f"no fake for {host}"})
        if callable(body):
            body = body(request)
        if isinstance(body, httpx.Response):
            return body
        return httpx.Response(200, content=json.dumps(body), headers={"Content-Type": "application/json"})
    return httpx.MockTransport(handler)


# ----------------------------------------------------------------------------- rasters
def _write(path: Path, data: np.ndarray, crs: str, transform, nodata, scale=None, offset=None) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(path, "w", driver="GTiff", width=data.shape[1], height=data.shape[0], count=1,
                       dtype=data.dtype.name, crs=crs, transform=transform, nodata=nodata, tiled=True) as ds:
        ds.write(data, 1)
        if scale is not None:
            ds.scales, ds.offsets = (scale,), (offset or 0.0,)
    return str(path)


def make_rasters(root: Path) -> dict[str, str]:
    rng = np.random.default_rng(42)
    utm = from_origin(395000, 5675000, 30, 30)          # covers Dresden in UTM 33N
    files = {
        "lwir11": _write(root / "lwir11.tif", rng.integers(43000, 48000, (1000, 1100), dtype="uint16"),
                         "EPSG:32633", utm, 0, 0.00341802, 149.0),
        "qa_pixel": _write(root / "qa_pixel.tif", np.full((1000, 1100), 21824, dtype="uint16"), "EPSG:32633", utm, 1),
        "red": _write(root / "red.tif", rng.integers(8000, 12000, (1000, 1100), dtype="uint16"), "EPSG:32633", utm, 0),
        "nir08": _write(root / "nir08.tif", rng.integers(12000, 20000, (1000, 1100), dtype="uint16"), "EPSG:32633", utm, 0),
        "B04": _write(root / "B04.tif", rng.integers(500, 1500, (1000, 1100), dtype="uint16"), "EPSG:32633", utm, 0),
        "B08": _write(root / "B08.tif", rng.integers(2000, 4000, (1000, 1100), dtype="uint16"), "EPSG:32633", utm, 0),
        "SCL": _write(root / "SCL.tif", np.full((1000, 1100), 4, dtype="uint8"), "EPSG:32633", utm, 0),
    }
    geo = from_origin(13.0, 51.5, 0.01, 0.01)            # ~1 km, EPSG:4326
    files["LST_Day_1km"] = _write(root / "lst_day.tif", np.full((100, 150), 15000, dtype="uint16"), "EPSG:4326", geo, 0)
    files["LST_Night_1km"] = _write(root / "lst_night.tif", np.full((100, 150), 14200, dtype="uint16"), "EPSG:4326", geo, 0)
    files["QC_Day"] = _write(root / "qc_day.tif", np.zeros((100, 150), dtype="uint8"), "EPSG:4326", geo, 255)
    files["QC_Night"] = _write(root / "qc_night.tif", np.zeros((100, 150), dtype="uint8"), "EPSG:4326", geo, 255)
    files["map"] = _write(root / "worldcover.tif", rng.choice(np.array([10, 30, 50, 80], dtype="uint8"), (600, 1000)),
                          "EPSG:4326", from_origin(13.3, 51.3, 0.001, 0.001), 0)
    pop = rng.uniform(0, 300, (600, 1000)).astype("float32")
    pop[:5, :] = -99999.0
    files["population"] = _write(root / "worldpop.tif", pop, "EPSG:4326", from_origin(13.3, 51.3, 0.001, 0.001), -99999.0)
    return files


def _item(item_id, collection, dt, assets, *, cloud=None, platform=None, footprint=None, end=None):
    props = {"datetime": dt}
    if cloud is not None:
        props["eo:cloud_cover"] = cloud
    if platform:
        props["platform"] = platform
    if end:
        props.update(start_datetime=dt, end_datetime=end, datetime=None)
    return {"type": "Feature", "id": item_id, "collection": collection,
            "geometry": mapping(footprint or box(13.0, 50.5, 14.5, 51.6)), "properties": props,
            "assets": {k: {"href": v} for k, v in assets.items()}}


class FakeStac:
    """A STAC 'API' returning items whose hrefs are local GeoTIFFs."""

    def __init__(self, files: dict[str, str]):
        f = files
        ls = {k: f[k] for k in ("lwir11", "qa_pixel", "red", "nir08")}
        s2 = {k: f[k] for k in ("B04", "B08", "SCL")}
        md = {k: f[k] for k in ("LST_Day_1km", "LST_Night_1km", "QC_Day", "QC_Night")}
        self.items = {
            "landsat-c2-l2": [
                _item("LC09_L2SP_192025_20250712_02_T1", "landsat-c2-l2", "2025-07-12T10:02:00Z", ls, cloud=3.1, platform="landsat-9"),
                _item("LC08_L2SP_192025_20250704_02_T1", "landsat-c2-l2", "2025-07-04T10:02:00Z", ls, cloud=12.0, platform="landsat-8"),
                # adjacent WRS row of the same Landsat 9 pass – must not count as a second scene
                _item("LC09_L2SP_192024_20250712_02_T1", "landsat-c2-l2", "2025-07-12T10:01:36Z", ls, cloud=3.1, platform="landsat-9"),
                _item("LE07_cloudless_but_ETM", "landsat-c2-l2", "2025-07-01T10:00:00Z", ls, cloud=0.0, platform="landsat-7"),
                _item("LC08_cloudy", "landsat-c2-l2", "2025-07-20T10:02:00Z", ls, cloud=75.0, platform="landsat-8"),
                _item("LC08_edge", "landsat-c2-l2", "2025-07-28T10:02:00Z", ls, cloud=1.0, platform="landsat-8",
                      footprint=box(13.0, 50.5, 13.7, 51.6)),
            ],
            "sentinel-2-l2a": [
                _item("S2B_MSIL2A_20250705T101559_R065_T33UVS", "sentinel-2-l2a", "2025-07-05T10:15:59Z", s2, cloud=0.4),
                _item("S2A_missing_scl", "sentinel-2-l2a", "2025-07-06T10:15:59Z", {"B04": f["B04"], "B08": f["B08"]}, cloud=0.1),
            ],
            "modis-11A1-061": [
                _item("MOD11A1.A2025190.h18v03.061", "modis-11A1-061", "2025-07-09T00:00:00Z", md),
                _item("MOD11A1.A2025191.h18v03.061", "modis-11A1-061", "2025-07-10T00:00:00Z", md),
            ],
            "esa-worldcover": [
                _item("ESA_WorldCover_10m_2021_v200_N51E012", "esa-worldcover", "2021-01-01T00:00:00Z",
                      {"map": f["map"]}, end="2021-12-31T23:59:59Z"),
                _item("ESA_WorldCover_10m_2020_v100_N51E012", "esa-worldcover", "2020-01-01T00:00:00Z",
                      {"map": f["map"]}, end="2020-12-31T23:59:59Z"),
            ],
        }
        self.searches: list[tuple] = []
        self.signed: list[str] = []

    def search(self, collection, geometry, datetime, limit):
        self.searches.append((collection, datetime))
        return [json.loads(json.dumps(i)) for i in self.items.get(collection, [])]

    def get_items(self, collection, ids):
        self.searches.append((collection, "ids:" + ",".join(ids)))
        return [json.loads(json.dumps(i)) for i in self.items.get(collection, []) if i["id"] in ids]

    def sign(self, href):
        self.signed.append(href)
        return href


def overpass_boundary_handler(name: str = "Dresden"):
    """Overpass answering the boundary fallback: is_in → admin areas, rel(id) → geometry."""
    from urllib.parse import parse_qs

    ring = list(DRESDEN.exterior.coords)
    def handler(request):
        query = parse_qs(request.content.decode())["data"][0]
        if "is_in(" in query:
            return {"elements": [
                {"type": "relation", "id": 51477, "tags": {"name": "Deutschland", "name:en": "Germany", "admin_level": "2", "boundary": "administrative"}},
                {"type": "relation", "id": 62467, "tags": {"name": "Sachsen", "admin_level": "4", "boundary": "administrative"}},
                {"type": "relation", "id": 191645, "tags": {"name": name, "admin_level": "6", "boundary": "administrative"}},
            ]}
        if "rel(191645)" in query:
            return {"elements": [{"type": "relation", "id": 191645, "tags": {"name": name},
                                  "members": [{"type": "way", "ref": 1, "role": "outer", "geometry": _geom(ring[:5])},
                                              {"type": "way", "ref": 2, "role": "outer", "geometry": _geom(ring[4:])}]}]}
        return overpass_payload()
    return handler

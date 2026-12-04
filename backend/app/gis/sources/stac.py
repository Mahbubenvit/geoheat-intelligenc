"""Satellite products from a STAC API (default: Microsoft Planetary Computer, free).

Each ``DatasetSpec`` states which collection to search, which assets to clip,
their scale/offset, and what the product is used for. Asset keys and scale
factors were checked against the Planetary Computer collection metadata:

* landsat-c2-l2 – ``lwir11`` = ST_B10 surface temperature, K = DN·0.00341802 + 149;
  ``qa_pixel`` = CFMASK bit flags (clouds/shadows), ``red``/``nir08`` for NDVI.
* sentinel-2-l2a – ``B04`` red, ``B08`` NIR (10 m), ``SCL`` scene classification.
  Sentinel-2 has no thermal band: it is never used for temperature.
* modis-11A1-061 – ``LST_Day_1km`` / ``LST_Night_1km``, K = DN·0.02, QC bands.
* esa-worldcover – ``map`` land cover classes (50 = built-up), 2020 v100 / 2021 v200.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Protocol

from shapely.geometry import MultiPolygon, mapping, shape

from app.gis.sources.http import SourceError


@dataclass(frozen=True)
class AssetSpec:
    key: str
    role: str
    scale: float | None = None
    offset: float | None = None
    unit: str | None = None
    categorical: bool = False


@dataclass(frozen=True)
class DatasetSpec:
    name: str                     # our short name (CLI / API)
    collection: str               # STAC collection id
    data_source: str              # data_sources.name
    satellite: str                # fallback when the item has no "platform"
    sensor: str
    resolution_m: float
    assets: tuple[AssetSpec, ...]
    product_types: tuple[str, ...]  # satellite_observations.product_type rows to create
    cloud_property: str | None = "eo:cloud_cover"
    platforms: tuple[str, ...] = ()  # restrict (e.g. Landsat 8/9 only – TIRS thermal)
    static: bool = False             # land cover: ignore the user's date range
    default_max_scenes: int = 2
    notes: str = ""


DATASETS: dict[str, DatasetSpec] = {
    "landsat": DatasetSpec(
        name="landsat", collection="landsat-c2-l2", data_source="landsat_c2_l2",
        satellite="Landsat", sensor="OLI/TIRS", resolution_m=30,
        assets=(
            AssetSpec("lwir11", "surface_temperature", scale=0.00341802, offset=149.0, unit="kelvin"),
            AssetSpec("qa_pixel", "cloud_mask", categorical=True),
            AssetSpec("red", "red", scale=0.0000275, offset=-0.2, unit="reflectance"),
            AssetSpec("nir08", "nir", scale=0.0000275, offset=-0.2, unit="reflectance"),
        ),
        product_types=("LST",), platforms=("landsat-8", "landsat-9"),
        notes="Thermal band acquired at 100 m, delivered resampled to 30 m; ~10:30 local overpass.",
    ),
    "sentinel2": DatasetSpec(
        name="sentinel2", collection="sentinel-2-l2a", data_source="sentinel2_l2a",
        satellite="Sentinel-2", sensor="MSI", resolution_m=10,
        assets=(
            AssetSpec("B04", "red", scale=0.0001, unit="reflectance"),
            AssetSpec("B08", "nir", scale=0.0001, unit="reflectance"),
            AssetSpec("SCL", "scene_classification", categorical=True),
        ),
        product_types=("SURFACE_REFLECTANCE",),
        notes="Used for NDVI only – no thermal band. Processing baseline ≥04.00 adds a −1000 DN offset "
              "(BOA_ADD_OFFSET), handled in Stage 6.",
    ),
    "modis": DatasetSpec(
        name="modis", collection="modis-11A1-061", data_source="modis_lst_daily",
        satellite="Terra", sensor="MODIS", resolution_m=1000,
        assets=(
            AssetSpec("LST_Day_1km", "lst_day", scale=0.02, unit="kelvin"),
            AssetSpec("LST_Night_1km", "lst_night", scale=0.02, unit="kelvin"),
            AssetSpec("QC_Day", "qc_day", categorical=True),
            AssetSpec("QC_Night", "qc_night", categorical=True),
        ),
        product_types=("LST_DAY", "LST_NIGHT"), cloud_property=None, default_max_scenes=3,
        notes="1 km daily day/night LST; clear-sky pixels only (QC). Coarse – use for timing and night heat.",
    ),
    "worldcover": DatasetSpec(
        name="worldcover", collection="esa-worldcover", data_source="esa_worldcover",
        satellite="Sentinel-1/2", sensor="ESA WorldCover", resolution_m=10,
        assets=(AssetSpec("map", "land_cover", categorical=True),),
        product_types=("LAND_COVER",), cloud_property=None, static=True, default_max_scenes=4,
        notes="Static 2020/2021 product; class 50 = built-up, 10 = tree cover, 30 = grassland.",
    ),
}


@dataclass
class Scene:
    id: str
    collection: str
    platform: str | None
    datetime: date
    end_datetime: date | None
    cloud_cover: float | None
    footprint: MultiPolygon
    coverage: float                      # fraction of the city boundary inside the footprint
    assets: dict[str, dict[str, Any]]    # key → {"href": unsigned href, ...}
    properties: dict[str, Any] = field(default_factory=dict)


class StacSearcher(Protocol):
    def search(self, collection: str, geometry: dict, datetime: str | None, limit: int) -> list[dict]: ...
    def get_items(self, collection: str, ids: list[str]) -> list[dict]: ...
    def sign(self, href: str) -> str: ...


class PlanetaryComputerSearcher:
    """pystac-client + planetary-computer URL signing (anonymous, free)."""

    def __init__(self, url: str):
        try:
            import planetary_computer
            import pystac_client
        except ImportError as exc:  # pragma: no cover
            raise SourceError("pystac-client and planetary-computer are required: pip install -r requirements.txt") from exc
        self._pc = planetary_computer
        try:
            self._client = pystac_client.Client.open(url)
        except Exception as exc:  # network / DNS / proxy
            raise SourceError(f"STAC API {url} unreachable: {exc.__class__.__name__}: {exc}") from exc

    def search(self, collection: str, geometry: dict, datetime: str | None, limit: int) -> list[dict]:
        try:
            s = self._client.search(collections=[collection], intersects=geometry, datetime=datetime, max_items=limit)
            return [item.to_dict() for item in s.items()]
        except Exception as exc:
            raise SourceError(f"STAC search in {collection} failed: {exc.__class__.__name__}: {exc}") from exc

    def get_items(self, collection: str, ids: list[str]) -> list[dict]:
        try:
            s = self._client.search(collections=[collection], ids=list(ids), max_items=len(ids))
            return [item.to_dict() for item in s.items()]
        except Exception as exc:
            raise SourceError(f"STAC lookup in {collection} failed: {exc.__class__.__name__}: {exc}") from exc

    def sign(self, href: str) -> str:
        return self._pc.sign_url(href)


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value[:10]) if value else None


def to_scene(item: dict, boundary: MultiPolygon) -> Scene:
    props = item.get("properties", {})
    footprint = shape(item["geometry"])
    footprint = footprint if isinstance(footprint, MultiPolygon) else MultiPolygon([footprint])
    inter = footprint.intersection(boundary).area
    return Scene(
        id=item["id"], collection=item.get("collection", ""), platform=props.get("platform"),
        datetime=_date(props.get("datetime") or props.get("start_datetime")),  # type: ignore[arg-type]
        end_datetime=_date(props.get("end_datetime")),
        cloud_cover=props.get("eo:cloud_cover"),
        footprint=footprint, coverage=round(inter / boundary.area, 4) if boundary.area else 0.0,
        assets={k: dict(v) for k, v in item.get("assets", {}).items()}, properties=props,
    )


def find_scenes(
    searcher: StacSearcher, spec: DatasetSpec, boundary: MultiPolygon, *, start: date, end: date,
    max_cloud: float, max_scenes: int, min_coverage: float = 0.95, search_limit: int = 200,
) -> tuple[list[Scene], dict[str, Any]]:
    """Candidate scenes covering the city, best first: full coverage, below the cloud
    limit, least cloudy, then newest. The caller ingests from the top until it has
    ``max_scenes`` good ones (a candidate can still fail, e.g. a missing asset).
    Returns (ranked candidates, coverage report)."""
    dt = None if spec.static else f"{start.isoformat()}/{end.isoformat()}"
    items = searcher.search(spec.collection, mapping(boundary.envelope), dt, search_limit)
    scenes = [to_scene(i, boundary) for i in items]
    report: dict[str, Any] = {"dataset": spec.name, "collection": spec.collection, "found": len(scenes),
                              "date_range": None if spec.static else [start.isoformat(), end.isoformat()]}
    if spec.platforms:
        scenes = [s for s in scenes if (s.platform or "").lower() in spec.platforms]
    report["after_platform_filter"] = len(scenes)
    if spec.static:
        # Tiled static maps (e.g. WorldCover 3°×3°): take every tile of the newest
        # year whose tiles together cover the city.
        chosen = []
        for year in sorted({s.datetime.year for s in scenes}, reverse=True):
            tiles = [s for s in scenes if s.datetime.year == year and s.coverage > 0]
            if sum(t.coverage for t in tiles) >= min_coverage:
                chosen = sorted(tiles, key=lambda t: -t.coverage)
                break
        report["covering_city"] = len(chosen)
        report["below_cloud_limit"] = len(chosen)
    else:
        full = [s for s in scenes if s.coverage >= min_coverage]
        report["covering_city"] = len(full)
        usable = ([s for s in full if s.cloud_cover is not None and s.cloud_cover <= max_cloud]
                  if spec.cloud_property else full)
        report["below_cloud_limit"] = len(usable)
        usable.sort(key=lambda s: (s.cloud_cover if s.cloud_cover is not None else 0.0, -s.datetime.toordinal()))
        # One scene per satellite pass: adjacent WRS rows / tiles from the same platform
        # and day are the same acquisition and add no information.
        seen: set[tuple[str | None, date]] = set()
        chosen = []
        for s in usable:
            key = (s.platform, s.datetime)
            if key not in seen:
                seen.add(key)
                chosen.append(s)
        report["duplicate_passes_skipped"] = len(usable) - len(chosen)
    report["candidates"] = len(chosen)
    report["max_scenes"] = max_scenes
    if scenes:
        report["available_dates"] = [min(s.datetime for s in scenes).isoformat(), max(s.datetime for s in scenes).isoformat()]
    return chosen, report


def list_passes(searcher: StacSearcher, spec: DatasetSpec, boundary: MultiPolygon, *, start: date, end: date,
                min_coverage: float = 0.95, search_limit: int = 400) -> list[dict[str, Any]]:
    """Every satellite pass over the city in a period, oldest first, for a scene picker.

    One entry per (platform, day) – adjacent rows/tiles of the same pass are merged to
    the item that covers most of the city. Nothing is filtered by cloud: the person
    decides. ``usable`` says whether a single item covers the city well enough to be
    processed (≥ ``min_coverage``)."""
    if spec.static:
        raise ValueError(f"{spec.name} is a static product – there are no passes to choose from")
    items = searcher.search(spec.collection, mapping(boundary.envelope), f"{start.isoformat()}/{end.isoformat()}",
                            search_limit)
    scenes = [to_scene(i, boundary) for i in items]
    if spec.platforms:
        scenes = [s for s in scenes if (s.platform or "").lower() in spec.platforms]
    best: dict[tuple[str | None, date], Scene] = {}
    for sc in scenes:
        key = (sc.platform, sc.datetime)
        cur = best.get(key)
        if cur is None or (sc.coverage, -(sc.cloud_cover or 0)) > (cur.coverage, -(cur.cloud_cover or 0)):
            best[key] = sc
    return [{"id": sc.id, "date": sc.datetime.isoformat(), "platform": sc.platform,
             "cloud_cover": None if sc.cloud_cover is None else round(float(sc.cloud_cover), 1),
             "coverage": sc.coverage, "usable": sc.coverage >= min_coverage and not missing_assets(spec, sc)}
            for sc in sorted(best.values(), key=lambda x: (x.datetime, x.platform or ""))]


def missing_assets(spec: DatasetSpec, scene: Scene) -> list[str]:
    return [a.key for a in spec.assets if a.key not in scene.assets]


SignFn = Callable[[str], str]

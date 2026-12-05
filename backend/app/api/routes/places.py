"""Countries and cities: listing, search, detail, comparison."""

from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Response
from sqlalchemy import case, false, func, select, true

from app.api.deps import DbSession, Pagination
from app.core.errors import AppError, not_found
from app.models import City, Country, TemperatureStatistics, VulnerabilityResult
from app.schemas.common import Feature, Page
from app.schemas.domain import AnalysedCity, CityComparison, CityDetail, CityOut, CitySearchHit, CountryOut
from app.services import stats
from app.services.geo import geojson_expr, load_geojson
from app.services.places import city_select, get_city_row, like_prefix

router = APIRouter(tags=["places"])

CACHE_REFERENCE = "public, max-age=300"
Continent = Literal["Africa", "Antarctica", "Asia", "Europe", "North America", "Oceania",
                    "South America", "Seven seas (open ocean)"]


def _bbox(value: str | None) -> tuple[float, float, float, float] | None:
    if not value:
        return None
    try:
        minx, miny, maxx, maxy = (float(v) for v in value.split(","))
    except ValueError:
        raise AppError(422, "invalid_bbox", "bbox must be 'minLon,minLat,maxLon,maxLat'") from None
    if not (-180 <= minx < maxx <= 180 and -90 <= miny < maxy <= 90):
        raise AppError(422, "invalid_bbox", "bbox out of range or min ≥ max")
    return minx, miny, maxx, maxy


BBoxQuery = Annotated[str | None, Query(description="minLon,minLat,maxLon,maxLat (WGS 84)",
                                        examples=["13.5,50.9,14.0,51.2"])]


# ----------------------------------------------------------------------------- countries
@router.get("/countries", response_model=Page[CountryOut])
def list_countries(
    db: DbSession, page: Pagination, response: Response,
    continent: Continent | None = None,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
):
    stmt = select(Country)
    if continent:
        stmt = stmt.where(Country.continent == continent)
    if q:
        stmt = stmt.where(func.lower(Country.name).like("%" + like_prefix(q.lower()), escape="\\"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(Country.name).limit(page.limit).offset(page.offset)).all()
    response.headers["Cache-Control"] = CACHE_REFERENCE
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/countries/{iso_code}", response_model=Feature)
def get_country(
    iso_code: Annotated[str, Path(pattern=r"^[A-Za-z0-9]{3}$")], db: DbSession, response: Response,
    simplify: Annotated[float, Query(ge=0, le=0.5, description="Simplification tolerance in degrees")] = 0.01,
):
    """Country boundary as a GeoJSON Feature (Natural Earth 1:50m, display scale)."""
    row = db.execute(
        select(Country, geojson_expr(Country.geometry, simplify or None).label("gj"))
        .where(Country.iso_code == iso_code.upper())
    ).one_or_none()
    if row is None:
        raise not_found("Country", iso_code)
    c = row.Country
    response.headers["Cache-Control"] = CACHE_REFERENCE
    return Feature(id=c.id, geometry=load_geojson(row.gj),
                   properties={"iso_code": c.iso_code, "name": c.name, "continent": c.continent,
                               "source": "Natural Earth 1:50m Admin-0 (public domain)"})


# ----------------------------------------------------------------------------- cities
@router.get("/cities", response_model=Page[CityOut])
def list_cities(
    db: DbSession, page: Pagination, response: Response,
    country: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9]{3}$", description="ISO alpha-3")] = None,
    continent: Continent | None = None,
    min_population: Annotated[int | None, Query(ge=0)] = None,
    has_boundary: bool | None = None,
    bbox: BBoxQuery = None,
    sort: Literal["population", "name"] = "population",
):
    stmt = city_select()
    if country:
        stmt = stmt.where(Country.iso_code == country.upper())
    if continent:
        stmt = stmt.where(Country.continent == continent)
    if min_population is not None:
        stmt = stmt.where(City.population >= min_population)
    if has_boundary is not None:
        stmt = stmt.where(City.geometry.is_not(None) if has_boundary else City.geometry.is_(None))
    if (b := _bbox(bbox)) is not None:
        stmt = stmt.where(City.location.op("&&")(func.ST_MakeEnvelope(*b, 4326)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    order = (City.population.desc().nulls_last(), City.id) if sort == "population" else (City.name_ascii, City.id)
    rows = db.execute(stmt.order_by(*order).limit(page.limit).offset(page.offset)).mappings().all()
    response.headers["Cache-Control"] = CACHE_REFERENCE
    return Page(items=[CityOut(**r) for r in rows], total=total, limit=page.limit, offset=page.offset)


@router.get("/cities/search", response_model=list[CitySearchHit])
def search_cities(
    db: DbSession,
    q: Annotated[str, Query(min_length=2, max_length=100, description="City name, typo-tolerant")],
    country: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9]{3}$")] = None,
    limit: Annotated[int, Query(ge=1, le=25)] = 10,
):
    """Fuzzy search over ~7,300 cities (trigram similarity on the ASCII name),
    ranked by similarity then population. Uses the GIN trigram index."""
    term = q.strip().lower()
    name = func.lower(City.name_ascii)
    prefix = name.like(like_prefix(term), escape="\\")
    # Prefix matches score at least 0.9 so short queries ("san") still rank sensibly.
    score = func.greatest(func.similarity(name, term), case((prefix, 0.9), else_=0.0))
    stmt = city_select(score.label("score")).where(name.op("%")(term) | prefix)
    if country:
        stmt = stmt.where(Country.iso_code == country.upper())
    rows = db.execute(
        stmt.order_by(score.desc(), City.population.desc().nulls_last()).limit(limit)
    ).mappings().all()
    return [CitySearchHit(**{**r, "score": round(float(r["score"]), 3)}) for r in rows]


MAX_COMPARE = 10


@router.get("/cities/analysed", response_model=list[AnalysedCity])
def analysed_cities(db: DbSession, response: Response):
    """Cities that have processed results (land surface temperature or a UHVI run),
    newest first. Used to pick cities for comparison; all other cities show "No data"."""
    lst = (select(TemperatureStatistics.city_id.label("city_id"),
                  TemperatureStatistics.observation_date.label("d"),
                  TemperatureStatistics.is_sample.label("s"), false().label("u")))
    uhvi = (select(VulnerabilityResult.city_id, func.date(VulnerabilityResult.analysis_date),
                   VulnerabilityResult.is_sample, true()))
    res = lst.union_all(uhvi).subquery()
    agg = (select(res.c.city_id, func.max(res.c.d).label("latest_result"), func.bool_or(res.c.u).label("has_uhvi"),
                  func.bool_and(res.c.s).label("is_sample")).group_by(res.c.city_id).subquery())
    rows = db.execute(
        city_select(agg.c.latest_result, agg.c.has_uhvi, agg.c.is_sample)
        .join(agg, agg.c.city_id == City.id)
        .order_by(agg.c.is_sample, agg.c.latest_result.desc(), City.name_ascii)
    ).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [AnalysedCity(**r) for r in rows]


@router.get("/cities/compare", response_model=CityComparison)
def compare_cities(
    db: DbSession,
    ids: Annotated[str, Query(description=f"2–{MAX_COMPARE} comma-separated city ids", examples=["835,1,2"])],
):
    """Side-by-side summary statistics. Each city's block states the dates and
    sources of its numbers; cities without processed data show nulls and notes,
    not zeros."""
    try:
        city_ids = list(dict.fromkeys(int(i) for i in ids.split(",") if i.strip()))
    except ValueError:
        raise AppError(422, "invalid_ids", "ids must be comma-separated integers") from None
    if not 2 <= len(city_ids) <= MAX_COMPARE:
        raise AppError(422, "invalid_ids", f"Provide between 2 and {MAX_COMPARE} distinct city ids")
    return CityComparison(
        cities=[stats.city_statistics(db, cid) for cid in city_ids],
        metrics=["heat.day.mean_lst_c", "heat.day.hotspot_area_km2", "vegetation.mean_ndvi",
                 "vegetation.vegetation_percentage", "population.population_high_or_very_high_uhvi",
                 "vulnerability.mean_uhvi"],
    )


@router.get("/cities/{city_id}", response_model=CityDetail)
def get_city(city_id: int, db: DbSession):
    row = get_city_row(db, city_id, geojson_expr(City.geometry).label("boundary_gj"))
    data = dict(row._mapping)
    boundary = load_geojson(data.pop("boundary_gj"))
    return CityDetail(**data, boundary=boundary, data_availability=stats.data_availability(db, city_id))

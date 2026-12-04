"""Queries for countries and cities shared by several routers."""

from __future__ import annotations

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.core.errors import not_found
from app.models import City, Country

CITY_COLUMNS = (
    City.id, City.name, City.name_ascii, City.city_code, City.admin1_name,
    Country.iso_code.label("country_iso"), Country.name.label("country_name"),
    City.population, City.population_source, City.latitude, City.longitude, City.area_km2,
    City.geometry.is_not(None).label("has_boundary"),
)


def city_select(*extra) -> Select:
    return select(*CITY_COLUMNS, *extra).join(Country, Country.id == City.country_id)


def get_city_row(db: Session, city_id: int, *extra):
    row = db.execute(city_select(*extra).where(City.id == city_id)).one_or_none()
    if row is None:
        raise not_found("City", city_id)
    return row


def ensure_city(db: Session, city_id: int) -> City:
    city = db.get(City, city_id)
    if city is None:
        raise not_found("City", city_id)
    return city


def like_prefix(term: str) -> str:
    """Escape LIKE wildcards in user input and append a trailing '%'."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

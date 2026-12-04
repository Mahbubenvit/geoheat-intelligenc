"""Reference / administrative entities: countries, cities, analysis areas, data sources."""

from __future__ import annotations

from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    Double,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import STORAGE_SRID, Base, CreatedAtMixin


def geom(geometry_type: str, nullable: bool = False):
    """Geometry column in EPSG:4326. GiST indexes are declared explicitly in
    ``__table_args__`` so the models and the Alembic migration stay identical."""
    return mapped_column(
        Geometry(geometry_type, srid=STORAGE_SRID, spatial_index=False), nullable=nullable
    )


# Area in km² / m², computed on the WGS 84 ellipsoid. Stored as a generated
# column so it can never drift from the geometry it describes.
AREA_KM2_SQL = "ST_Area({col}::geography) / 1000000.0"
AREA_M2_SQL = "ST_Area({col}::geography)"


class DataSource(CreatedAtMixin, Base):
    """Catalogue of every dataset the platform uses (provenance + licensing)."""

    __tablename__ = "data_sources"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    provider: Mapped[str] = mapped_column(String(200), nullable=False)
    dataset_name: Mapped[str] = mapped_column(String(200), nullable=False)
    license: Mapped[str] = mapped_column(String(200), nullable=False)
    update_frequency: Mapped[str | None] = mapped_column(String(100))
    documentation_url: Mapped[str | None] = mapped_column(Text)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    __table_args__ = (
        CheckConstraint("documentation_url IS NULL OR documentation_url ~* '^https?://'", name="documentation_url_http"),
        CheckConstraint("jsonb_typeof(metadata) = 'object'", name="metadata_is_object"),
    )


class Country(CreatedAtMixin, Base):
    __tablename__ = "countries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    iso_code: Mapped[str] = mapped_column(String(3), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    continent: Mapped[str] = mapped_column(String(40), nullable=False)
    geometry = geom("MULTIPOLYGON")

    cities: Mapped[list[City]] = relationship(back_populates="country", passive_deletes=True)

    __table_args__ = (
        CheckConstraint("iso_code ~ '^[A-Z0-9]{3}$'", name="iso_code_format"),
        CheckConstraint(
            "continent IN ('Africa','Antarctica','Asia','Europe','North America','Oceania',"
            "'South America','Seven seas (open ocean)')",
            name="continent_valid",
        ),
        CheckConstraint("ST_IsValid(geometry)", name="geometry_valid"),
        Index("ix_countries_geometry", "geometry", postgresql_using="gist"),
    )


class City(CreatedAtMixin, Base):
    """A city. ``geometry`` is the administrative boundary and stays NULL until
    one has actually been retrieved (Stage 5, OSM) – we never fabricate one.
    ``location`` is the representative point, generated from lat/lon."""

    __tablename__ = "cities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    country_id: Mapped[int] = mapped_column(
        ForeignKey("countries.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    name_ascii: Mapped[str] = mapped_column(String(200), nullable=False)
    admin1_name: Mapped[str | None] = mapped_column(String(200))
    city_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    population: Mapped[int | None] = mapped_column(BigInteger)
    population_source: Mapped[str | None] = mapped_column(String(200))
    area_km2: Mapped[float | None] = mapped_column(
        Double, Computed(AREA_KM2_SQL.format(col="geometry"), persisted=True)
    )
    geometry = geom("MULTIPOLYGON", nullable=True)
    latitude: Mapped[float] = mapped_column(Double, nullable=False)
    longitude: Mapped[float] = mapped_column(Double, nullable=False)
    location = mapped_column(
        Geometry("POINT", srid=STORAGE_SRID, spatial_index=False),
        Computed("ST_SetSRID(ST_MakePoint(longitude, latitude), 4326)", persisted=True),
    )
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    source_id: Mapped[str] = mapped_column(String(60), nullable=False)

    country: Mapped[Country] = relationship(back_populates="cities")

    __table_args__ = (
        UniqueConstraint("source", "source_id"),
        CheckConstraint("latitude BETWEEN -90 AND 90", name="latitude_range"),
        CheckConstraint("longitude BETWEEN -180 AND 180", name="longitude_range"),
        CheckConstraint("population IS NULL OR population >= 0", name="population_non_negative"),
        CheckConstraint("city_code ~ '^[A-Z0-9-]+$'", name="city_code_format"),
        CheckConstraint("geometry IS NULL OR ST_IsValid(geometry)", name="geometry_valid"),
        Index("ix_cities_country_id", "country_id"),
        Index("ix_cities_geometry", "geometry", postgresql_using="gist"),
        Index("ix_cities_location", "location", postgresql_using="gist"),
        Index(
            "ix_cities_name_ascii_trgm",
            text("lower(name_ascii) gin_trgm_ops"),
            postgresql_using="gin",
        ),
        Index("ix_cities_population", text("population DESC NULLS LAST")),
    )


class AnalysisArea(CreatedAtMixin, Base):
    """A user- or system-defined zone inside a city (neighbourhood, district,
    custom polygon) that results can be aggregated to."""

    __tablename__ = "analysis_areas"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="CASCADE"), nullable=False)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    area_type: Mapped[str] = mapped_column(String(40), nullable=False, server_default="custom")
    boundary_geometry = geom("MULTIPOLYGON")
    area_km2: Mapped[float] = mapped_column(
        Double, Computed(AREA_KM2_SQL.format(col="boundary_geometry"), persisted=True)
    )

    __table_args__ = (
        CheckConstraint(
            "area_type IN ('city_boundary','district','neighbourhood','grid','custom')",
            name="area_type_valid",
        ),
        CheckConstraint("ST_IsValid(boundary_geometry)", name="boundary_valid"),
        Index("ix_analysis_areas_city_id", "city_id"),
        Index("ix_analysis_areas_project_id", "project_id"),
        # Names are unique per project; system areas (project_id NULL) unique per city.
        Index("uq_analysis_areas_project_id_name", "project_id", "name", unique=True,
              postgresql_where=text("project_id IS NOT NULL")),
        Index("uq_analysis_areas_city_id_name_system", "city_id", "name", unique=True,
              postgresql_where=text("project_id IS NULL")),
        Index("ix_analysis_areas_boundary_geometry", "boundary_geometry", postgresql_using="gist"),
    )

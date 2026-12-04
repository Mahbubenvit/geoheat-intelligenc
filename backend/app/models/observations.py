"""Satellite observations and the statistics derived from them.

Missing data is NULL, never 0. Every statistic row links to the observation
(scene/composite) it came from, so acquisition dates and sensors are always
traceable. Rows produced by the development seed have ``is_sample = true``.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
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
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin
from app.models.reference import geom


def _is_sample():
    return mapped_column(Boolean, nullable=False, server_default=text("false"))


class SatelliteObservation(CreatedAtMixin, Base):
    """Metadata for one raster product (a scene or a composite) covering a city.
    The pixels live in object storage at ``raster_storage_url``."""

    __tablename__ = "satellite_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="CASCADE"), nullable=False)
    data_source_id: Mapped[int | None] = mapped_column(ForeignKey("data_sources.id", ondelete="SET NULL"))
    satellite_name: Mapped[str] = mapped_column(String(60), nullable=False)
    sensor_name: Mapped[str] = mapped_column(String(60), nullable=False)
    product_type: Mapped[str] = mapped_column(String(40), nullable=False)
    scene_id: Mapped[str] = mapped_column(String(200), nullable=False)
    acquisition_date: Mapped[date] = mapped_column(Date, nullable=False)
    acquisition_end_date: Mapped[date | None] = mapped_column(Date)
    processing_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cloud_percentage: Mapped[float | None] = mapped_column(Double)
    source_dataset: Mapped[str] = mapped_column(String(120), nullable=False)
    raster_storage_url: Mapped[str | None] = mapped_column(Text)
    band_information: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    spatial_resolution: Mapped[float] = mapped_column(Double, nullable=False)
    footprint = geom("MULTIPOLYGON", nullable=True)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    is_sample: Mapped[bool] = _is_sample()

    __table_args__ = (
        UniqueConstraint("city_id", "source_dataset", "scene_id", "product_type"),
        CheckConstraint(
            "product_type IN ('LST_DAY','LST_NIGHT','LST','NDVI','SURFACE_REFLECTANCE',"
            "'LAND_COVER','BUILT_UP','POPULATION','SOCIAL')",
            name="product_type_valid",
        ),
        CheckConstraint("cloud_percentage IS NULL OR cloud_percentage BETWEEN 0 AND 100", name="cloud_range"),
        CheckConstraint("spatial_resolution > 0", name="resolution_positive"),
        CheckConstraint(
            "acquisition_end_date IS NULL OR acquisition_end_date >= acquisition_date",
            name="date_order",
        ),
        CheckConstraint(
            "raster_storage_url IS NULL OR raster_storage_url ~ '^(s3|gs|file|https?)://'",
            name="raster_url_scheme",
        ),
        CheckConstraint("jsonb_typeof(band_information) = 'object'", name="bands_is_object"),
        CheckConstraint("jsonb_typeof(metadata) = 'object'", name="metadata_is_object"),
        Index("ix_satellite_observations_city_id_acquisition_date", "city_id", "acquisition_date"),
        Index("ix_satellite_observations_data_source_id", "data_source_id"),
        Index("ix_satellite_observations_footprint", "footprint", postgresql_using="gist"),
    )


class TemperatureStatistics(CreatedAtMixin, Base):
    """Land Surface Temperature statistics (°C) for a city or a zone in it.

    LST is the radiative skin temperature of the surface – not air temperature.
    """

    __tablename__ = "temperature_statistics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="CASCADE"), nullable=False)
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("satellite_observations.id", ondelete="CASCADE"), nullable=False
    )
    time_of_day: Mapped[str] = mapped_column(String(10), nullable=False, server_default="day")
    mean_lst: Mapped[float | None] = mapped_column(Double)
    min_lst: Mapped[float | None] = mapped_column(Double)
    max_lst: Mapped[float | None] = mapped_column(Double)
    median_lst: Mapped[float | None] = mapped_column(Double)
    baseline_lst: Mapped[float | None] = mapped_column(Double)
    hotspot_area_km2: Mapped[float | None] = mapped_column(Double)
    valid_pixel_fraction: Mapped[float | None] = mapped_column(Double)
    observation_date: Mapped[date] = mapped_column(Date, nullable=False)
    geometry = geom("MULTIPOLYGON", nullable=True)
    is_sample: Mapped[bool] = _is_sample()

    __table_args__ = (
        CheckConstraint("time_of_day IN ('day','night')", name="time_of_day_valid"),
        # Plausible LST envelope on Earth, °C. Catches Kelvin / scale-factor bugs.
        CheckConstraint(
            "(mean_lst IS NULL OR mean_lst BETWEEN -90 AND 100) AND "
            "(min_lst IS NULL OR min_lst BETWEEN -90 AND 100) AND "
            "(max_lst IS NULL OR max_lst BETWEEN -90 AND 100) AND "
            "(median_lst IS NULL OR median_lst BETWEEN -90 AND 100)",
            name="lst_plausible_celsius",
        ),
        CheckConstraint(
            "min_lst IS NULL OR max_lst IS NULL OR min_lst <= max_lst", name="lst_min_le_max"
        ),
        CheckConstraint("hotspot_area_km2 IS NULL OR hotspot_area_km2 >= 0", name="hotspot_non_negative"),
        CheckConstraint(
            "valid_pixel_fraction IS NULL OR valid_pixel_fraction BETWEEN 0 AND 1",
            name="valid_fraction_range",
        ),
        Index("ix_temperature_statistics_city_id_observation_date", "city_id", "observation_date"),
        Index("ix_temperature_statistics_observation_id", "observation_id"),
        Index("ix_temperature_statistics_geometry", "geometry", postgresql_using="gist"),
    )


class VegetationStatistics(CreatedAtMixin, Base):
    """NDVI statistics (Sentinel-2 L2A or Landsat surface reflectance)."""

    __tablename__ = "vegetation_statistics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="CASCADE"), nullable=False)
    observation_id: Mapped[int] = mapped_column(
        ForeignKey("satellite_observations.id", ondelete="CASCADE"), nullable=False
    )
    observation_date: Mapped[date] = mapped_column(Date, nullable=False)
    mean_ndvi: Mapped[float | None] = mapped_column(Double)
    vegetation_percentage: Mapped[float | None] = mapped_column(Double)
    low_vegetation_area_km2: Mapped[float | None] = mapped_column(Double)
    ndvi_vegetation_threshold: Mapped[float] = mapped_column(
        Double, nullable=False, server_default=text("0.3")
    )
    valid_pixel_fraction: Mapped[float | None] = mapped_column(Double)
    geometry = geom("MULTIPOLYGON", nullable=True)
    is_sample: Mapped[bool] = _is_sample()

    __table_args__ = (
        CheckConstraint("mean_ndvi IS NULL OR mean_ndvi BETWEEN -1 AND 1", name="ndvi_range"),
        CheckConstraint("ndvi_vegetation_threshold BETWEEN -1 AND 1", name="threshold_range"),
        CheckConstraint(
            "vegetation_percentage IS NULL OR vegetation_percentage BETWEEN 0 AND 100",
            name="vegetation_pct_range",
        ),
        CheckConstraint(
            "low_vegetation_area_km2 IS NULL OR low_vegetation_area_km2 >= 0",
            name="low_veg_non_negative",
        ),
        CheckConstraint(
            "valid_pixel_fraction IS NULL OR valid_pixel_fraction BETWEEN 0 AND 1",
            name="valid_fraction_range",
        ),
        Index("ix_vegetation_statistics_city_id_observation_date", "city_id", "observation_date"),
        Index("ix_vegetation_statistics_observation_id", "observation_id"),
        Index("ix_vegetation_statistics_geometry", "geometry", postgresql_using="gist"),
    )


class PopulationGrid(CreatedAtMixin, Base):
    """One population grid cell (WorldPop / GHS-POP). ``population_count`` NULL
    means no-data, which is different from an uninhabited cell (0)."""

    __tablename__ = "population_grids"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="CASCADE"), nullable=False)
    data_source_id: Mapped[int | None] = mapped_column(ForeignKey("data_sources.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(120), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    cell_resolution_m: Mapped[float | None] = mapped_column(Double)
    population_count: Mapped[float | None] = mapped_column(Double)
    grid_geometry = geom("POLYGON")
    is_sample: Mapped[bool] = _is_sample()

    __table_args__ = (
        CheckConstraint("year BETWEEN 1975 AND 2100", name="year_range"),
        CheckConstraint("population_count IS NULL OR population_count >= 0", name="population_non_negative"),
        CheckConstraint("cell_resolution_m IS NULL OR cell_resolution_m > 0", name="resolution_positive"),
        Index("ix_population_grids_city_id_source_year", "city_id", "source", "year"),
        Index("ix_population_grids_grid_geometry", "grid_geometry", postgresql_using="gist"),
    )


class GreenSpace(CreatedAtMixin, Base):
    __tablename__ = "green_spaces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    city_id: Mapped[int] = mapped_column(ForeignKey("cities.id", ondelete="CASCADE"), nullable=False)
    data_source_id: Mapped[int | None] = mapped_column(ForeignKey("data_sources.id", ondelete="SET NULL"))
    name: Mapped[str | None] = mapped_column(String(300))
    green_space_type: Mapped[str] = mapped_column(String(40), nullable=False)
    area_m2: Mapped[float] = mapped_column(
        Double, Computed("ST_Area(geometry::geography)", persisted=True)
    )
    geometry = geom("MULTIPOLYGON")
    source: Mapped[str] = mapped_column(String(120), nullable=False)
    source_feature_id: Mapped[str | None] = mapped_column(String(80))
    is_public: Mapped[bool | None] = mapped_column(Boolean)
    is_sample: Mapped[bool] = _is_sample()

    __table_args__ = (
        UniqueConstraint("city_id", "source", "source_feature_id"),
        CheckConstraint(
            "green_space_type IN ('park','forest','garden','meadow','grassland','cemetery',"
            "'allotment','playground','nature_reserve','recreation_ground','tree_cover','other')",
            name="type_valid",
        ),
        CheckConstraint("ST_IsValid(geometry)", name="geometry_valid"),
        Index("ix_green_spaces_city_id", "city_id"),
        Index("ix_green_spaces_geometry", "geometry", postgresql_using="gist"),
    )


__all__ = [
    "GreenSpace",
    "PopulationGrid",
    "SatelliteObservation",
    "TemperatureStatistics",
    "VegetationStatistics",
]

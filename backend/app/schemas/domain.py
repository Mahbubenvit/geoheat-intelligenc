"""Request/response models for places, datasets, results, projects, analysis and reports."""

from __future__ import annotations

import datetime as dt

import math
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.common import ORMModel


# ----------------------------------------------------------------------------- places
class CountryOut(ORMModel):
    id: int
    iso_code: str
    name: str
    continent: str


class CityOut(ORMModel):
    id: int
    name: str
    name_ascii: str
    city_code: str
    admin1_name: str | None
    country_iso: str
    country_name: str
    population: int | None
    population_source: str | None
    latitude: float
    longitude: float
    area_km2: float | None
    has_boundary: bool


class CitySearchHit(CityOut):
    score: float = Field(description="Trigram similarity 0–1")


class AnalysedCity(CityOut):
    latest_result: date | None = Field(description="Latest satellite observation or UHVI run")
    has_uhvi: bool
    is_sample: bool = Field(description="True if every stored result for this city is synthetic sample data")


class CityDetail(CityOut):
    boundary: dict[str, Any] | None = Field(description="GeoJSON MultiPolygon, or null if not yet retrieved")
    data_availability: dict[str, Any]


# ----------------------------------------------------------------------------- datasets
class DataSourceOut(ORMModel):
    id: int
    name: str
    provider: str
    dataset_name: str
    license: str
    update_frequency: str | None
    documentation_url: str | None
    metadata: dict[str, Any] = Field(validation_alias="metadata_")


class DataSourceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9_]+$")
    provider: str = Field(min_length=1, max_length=200)
    dataset_name: str = Field(min_length=1, max_length=200)
    license: str = Field(min_length=1, max_length=200)
    update_frequency: str | None = Field(None, max_length=100)
    documentation_url: str | None = Field(None, pattern=r"^https?://", max_length=2000)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DataSourceUpdate(BaseModel):
    provider: str | None = Field(None, min_length=1, max_length=200)
    dataset_name: str | None = Field(None, min_length=1, max_length=200)
    license: str | None = Field(None, min_length=1, max_length=200)
    update_frequency: str | None = Field(None, max_length=100)
    documentation_url: str | None = Field(None, pattern=r"^https?://", max_length=2000)
    metadata: dict[str, Any] | None = None


class ObservationOut(ORMModel):
    id: int
    city_id: int
    satellite_name: str
    sensor_name: str
    product_type: str
    scene_id: str
    acquisition_date: date
    acquisition_end_date: date | None
    processing_date: datetime | None
    cloud_percentage: float | None
    source_dataset: str
    raster_storage_url: str | None
    band_information: dict[str, Any]
    spatial_resolution: float
    data_source: str | None = None
    is_sample: bool


# ----------------------------------------------------------------------------- results
class Provenance(BaseModel):
    observation_id: int
    satellite: str
    sensor: str
    source_dataset: str
    scene_id: str
    acquisition_date: date
    spatial_resolution_m: float
    cloud_percentage: float | None


class TemperatureStatOut(BaseModel):
    id: int
    time_of_day: Literal["day", "night"]
    observation_date: date
    mean_lst_c: float | None
    min_lst_c: float | None
    max_lst_c: float | None
    median_lst_c: float | None
    baseline_lst_c: float | None
    anomaly_c: float | None = Field(description="mean − baseline; null if either is missing")
    hotspot_area_km2: float | None
    valid_pixel_fraction: float | None
    is_sample: bool
    provenance: Provenance


class VegetationStatOut(BaseModel):
    id: int
    observation_date: date
    mean_ndvi: float | None
    vegetation_percentage: float | None
    ndvi_vegetation_threshold: float
    low_vegetation_area_km2: float | None
    valid_pixel_fraction: float | None
    is_sample: bool
    provenance: Provenance


class HeatSummary(BaseModel):
    observation_date: date
    mean_lst_c: float | None
    min_lst_c: float | None
    max_lst_c: float | None
    median_lst_c: float | None
    anomaly_c: float | None
    hotspot_area_km2: float | None
    valid_pixel_fraction: float | None
    source: str
    spatial_resolution_m: float
    is_sample: bool


class VegetationSummary(BaseModel):
    observation_date: date
    mean_ndvi: float | None
    vegetation_percentage: float | None
    ndvi_vegetation_threshold: float
    low_vegetation_area_km2: float | None
    valid_pixel_fraction: float | None
    source: str
    is_sample: bool


class PopulationSummary(BaseModel):
    source: str
    year: int
    grid_cells: int
    nodata_cells: int
    resolution_m: float | None
    population_in_grid: float | None
    population_high_or_very_high_uhvi: float | None
    population_covered_by_uhvi: float | None
    is_sample: bool


class UhviInputDates(BaseModel):
    heat: list[date] = Field(description="Satellite dates behind the heat component")
    vegetation: list[date] = Field(description="Satellite dates behind the vegetation component")


class VulnerabilitySummary(BaseModel):
    model_version: str
    weights: dict[str, float]
    analysis_date: datetime
    analysis_job_id: int | None
    units: int
    scored_units: int
    mean_uhvi: float | None
    class_counts: dict[str, int] = Field(description="Units per class; 'No data' for unscored units")
    is_sample: bool
    input_dates: UhviInputDates | None = Field(None, description="Null if the run did not record them")


class LstModelScore(BaseModel):
    name: str
    r2: float
    rmse_c: float
    mae_c: float


class LstModelImportance(BaseModel):
    feature: str
    label: str
    r2_drop: float = Field(description="Loss in held-out R² when this input is shuffled")


class LstModelReport(BaseModel):
    run_date: datetime
    trained_at: datetime
    outdated: bool = Field(description="True if the city was re-analysed after training")
    cells_used: int
    cells_total: int
    block_km: float
    folds: int
    cell_m: float
    lst_mean_c: float
    lst_sd_c: float
    chosen_model: str
    models: list[LstModelScore]
    importance: list[LstModelImportance]
    cells: list[tuple[int, int, float, float]] = Field(
        description="[column west→east, row south→north, observed °C, predicted °C]")


class HistoryPass(BaseModel):
    scene_id: str
    date: dt.date
    kind: Literal["temperature", "vegetation"]
    satellite: str | None
    sensor: str
    resolution_m: float
    valid_pixel_fraction: float
    mean_lst_c: float | None = None
    min_lst_c: float | None = None
    max_lst_c: float | None = None
    mean_ndvi: float | None = None
    vegetation_percentage: float | None = None
    ndvi_threshold: float | None = None


class GreenSpaceSummary(BaseModel):
    count: int
    total_area_km2: float | None
    sources: list[str]
    is_sample: bool


class CityStatistics(BaseModel):
    city_id: int
    city_name: str
    country_iso: str
    heat: dict[Literal["day", "night"], HeatSummary] | None
    vegetation: VegetationSummary | None
    population: PopulationSummary | None
    vulnerability: VulnerabilitySummary | None
    green_space: GreenSpaceSummary | None
    contains_sample_data: bool
    notes: list[str]


class CityComparison(BaseModel):
    cities: list[CityStatistics]
    metrics: list[str]


# ----------------------------------------------------------------------------- projects
class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    city_id: int = Field(gt=0)
    description: str | None = Field(None, max_length=5000)
    is_public: bool = False

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name must not be blank")
        return v.strip()


class ProjectUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = Field(None, max_length=5000)
    is_public: bool | None = None


class ProjectOut(ORMModel):
    id: int
    owner_id: int
    city_id: int
    name: str
    description: str | None
    is_public: bool
    created_at: datetime
    updated_at: datetime
    area_count: int = 0


class AreaOut(BaseModel):
    id: int
    name: str
    area_type: str
    area_km2: float


class AreaUploadResult(BaseModel):
    created: list[AreaOut]
    warnings: list[str]


# ----------------------------------------------------------------------------- analysis
class UHVIWeights(BaseModel):
    """Component weights. Must be non-negative and sum to 1."""

    H: float = Field(0.40, ge=0, le=1, description="Heat exposure")
    P: float = Field(0.30, ge=0, le=1, description="Population / social vulnerability")
    G: float = Field(0.20, ge=0, le=1, description="Lack of vegetation")
    B: float = Field(0.10, ge=0, le=1, description="Built-up intensity")
    S: float = Field(0.0, ge=0, le=1, description="Social sensitivity (needs an imported indicator)")

    @model_validator(mode="after")
    def _sum_to_one(self):
        total = self.H + self.P + self.G + self.B + self.S
        if not math.isclose(total, 1.0, abs_tol=1e-6):
            raise ValueError(f"weights must sum to 1 (got {total:.6f})")
        return self


ClassificationMethod = Literal["equal_interval", "quantile", "jenks"]


class VulnerabilityParams(BaseModel):
    weights: UHVIWeights = Field(default_factory=UHVIWeights)
    model_version: str = Field("uhvi-0.3", min_length=1, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")
    classification_method: ClassificationMethod = Field(
        "equal_interval", description="equal_interval (fixed 20/40/60/80), quantile (20 % per class) or jenks")


class SensitivityParams(BaseModel):
    """Options for the ``sensitivity`` job (weight robustness of a stored UHVI run)."""

    run_job_id: int | None = Field(None, gt=0, description="The run to test (default: the city's latest)")
    draws: int = Field(500, ge=50, le=5000, description="Monte Carlo weight draws")
    concentration: float = Field(50.0, ge=5, le=1000,
                                 description="Dirichlet concentration – lower = weights vary more (50 ≈ ±0.07)")
    delta: float = Field(0.1, gt=0, le=0.5, description="One-at-a-time weight change")
    seed: int = Field(0, ge=0)


SceneId = Annotated[str, StringConstraints(min_length=3, max_length=120, pattern=r"^[A-Za-z0-9._-]+$")]


class IngestParams(BaseModel):
    """Options for ``ingest_*`` jobs (open-data acquisition, Stage 5)."""

    datasets: list[Literal["landsat", "sentinel2", "modis", "worldcover"]] = Field(
        default_factory=lambda: ["landsat", "sentinel2", "modis", "worldcover"], min_length=1)
    start_date: date | None = Field(None, description="Default: the city's most recent hot season")
    end_date: date | None = None
    max_cloud: float = Field(20.0, ge=0, le=100, description="Max scene cloud cover, %")
    max_scenes: int | None = Field(None, ge=1, le=5, description="Scenes per dataset (default per dataset)")
    population_year: int | None = Field(None, ge=2000, le=2030)
    scene_ids: list[SceneId] | None = Field(
        None, max_length=20, description="ingest_satellite only: download exactly these scenes (from "
        "GET /cities/{id}/scenes) of the single dataset in `datasets`")

    @model_validator(mode="after")
    def _scenes(self):
        if self.scene_ids is not None:
            if len(self.datasets) != 1 or self.datasets[0] == "worldcover":
                raise ValueError("scene_ids needs exactly one of landsat, sentinel2 or modis in datasets")
            if not self.scene_ids:
                raise ValueError("scene_ids is empty")
        return self

    @model_validator(mode="after")
    def _dates(self):
        if (self.start_date is None) != (self.end_date is None):
            raise ValueError("give both start_date and end_date, or neither")
        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                raise ValueError("end_date must be on or after start_date")
            if (self.end_date - self.start_date).days > 366:
                raise ValueError("date range may span at most one year")
            if self.end_date > datetime.now(UTC).date():
                raise ValueError("end_date is in the future")
        return self


class AnalysisParams(BaseModel):
    """Options for the ``full`` job (Stage 6 raster pipeline → UHVI)."""

    resolution_m: float = Field(250, ge=100, le=2000, description="Analysis grid cell size in metres")
    weights: UHVIWeights = Field(default_factory=UHVIWeights)
    model_version: str = Field("uhvi-0.3", min_length=1, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")
    classification_method: ClassificationMethod = "equal_interval"
    hotspot_k: float = Field(1.0, ge=0, le=3, description="Hotspot = LST > city mean + k·σ")
    ndvi_threshold: float = Field(0.3, ge=0, le=0.9, description="NDVI at or above which a pixel is vegetated")
    scene_ids: list[SceneId] | None = Field(
        None, max_length=40, description="Use only these stored scenes for each time-varying product they belong "
        "to (scene picker); products without a listed scene keep all their scenes")


JobType = Literal["vulnerability", "full", "sensitivity", "ingest_boundary", "ingest_green_spaces", "ingest_satellite",
                  "ingest_population", "ingest_all"]
_PARAMS_BY_JOB = {"vulnerability": "VulnerabilityParams", "full": "AnalysisParams",
                  "sensitivity": "SensitivityParams"}


class AnalysisRunRequest(BaseModel):
    city_id: int = Field(gt=0)
    project_id: int | None = Field(None, gt=0)
    job_type: JobType = Field(
        "vulnerability",
        description="`sensitivity` tests how robust the latest UHVI run is to its weights. "
        "`full` runs the raster pipeline (LST, NDVI, population grid, built-up share) and "
        "computes a new UHVI. `vulnerability` recomputes the UHVI with your weights. `ingest_*` fetch open data "
        "(OSM boundary and green spaces, Landsat, Sentinel-2, MODIS, WorldCover, WorldPop) for the city.",
    )
    parameters: VulnerabilityParams | AnalysisParams | SensitivityParams | IngestParams = Field(
        default_factory=VulnerabilityParams,
        description="VulnerabilityParams (vulnerability), AnalysisParams (full), SensitivityParams (sensitivity) "
        "or IngestParams (ingest_*)")

    @model_validator(mode="before")
    @classmethod
    def _parse_parameters(cls, data: Any):
        if isinstance(data, dict):
            raw = data.get("parameters") or {}
            if isinstance(raw, dict):
                name = _PARAMS_BY_JOB.get(data.get("job_type", "vulnerability"), "IngestParams")
                model = {"VulnerabilityParams": VulnerabilityParams, "AnalysisParams": AnalysisParams,
                         "SensitivityParams": SensitivityParams, "IngestParams": IngestParams}[name]
                data = {**data, "parameters": model.model_validate(raw)}
        return data


class JobOut(ORMModel):
    id: int
    city_id: int
    project_id: int | None
    requested_by: int | None
    job_type: str
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"]
    parameters: dict[str, Any]
    result_summary: dict[str, Any] | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


# ----------------------------------------------------------------------------- reports
class ReportRequest(BaseModel):
    city_id: int = Field(gt=0)
    report_type: Literal["city_summary", "city_comparison", "action_plan"] = "city_summary"
    compare_city_ids: list[int] = Field(default_factory=list, max_length=5)
    title: str | None = Field(None, max_length=300)
    format: Literal["pdf", "json"] = "pdf"

    @model_validator(mode="after")
    def _comparison_needs_cities(self):
        if self.report_type == "city_comparison" and not self.compare_city_ids:
            raise ValueError("city_comparison requires compare_city_ids")
        return self


class ReportOut(ORMModel):
    id: int
    user_id: int | None
    city_id: int
    title: str
    report_type: str
    format: str
    download_url: str
    created_at: datetime


class SocialIndicatorOut(BaseModel):
    """The city's imported social-sensitivity indicator (UHVI component S)."""

    observation_id: int
    indicator: str
    source: str
    year: int | None
    license: str | None
    higher_is_more_vulnerable: bool
    input_kind: str
    value_range: list[float]
    valid_fraction: float
    imported_at: str | None


class UHVIModelOut(BaseModel):
    components: dict[str, str]
    default_weights: dict[str, float]
    presets: dict[str, dict[str, float]]
    classification_methods: list[str]
    classes: list[str]
    equal_interval_breaks: list[float]
    caveat: str


# ----------------------------------------------------------------------------- dashboard (Stage 8)
class HistogramBin(BaseModel):
    x0: float
    x1: float
    count: int
    # UHVI bins carry the class of their midpoint (run's own breaks)
    class_: str | None = Field(None, alias="class", serialization_alias="class")

    model_config = {"populate_by_name": True}


class Histogram(BaseModel):
    step: float
    n: int
    nodata: int
    bins: list[HistogramBin]


class DashboardRun(BaseModel):
    model_version: str
    weights: dict[str, float]
    classification_method: str
    class_breaks: list[float]
    analysis_date: str
    analysis_job_id: int | None
    units: int
    scored_units: int
    is_sample: bool
    has_inputs: bool
    sensitivity_tested: bool


class CityDashboard(BaseModel):
    """Chart data for one city. Distributions leave no-data cells out (counted in `nodata`)."""

    city_id: int
    run: DashboardRun | None
    timeseries: dict[str, list[dict[str, Any]]]
    histograms: dict[str, Histogram | None] | None = None
    lst_vs_ndvi: dict[str, Any] | None = None
    lst_by_builtup: list[dict[str, Any]] | None = None
    by_class: list[dict[str, Any]] | None = None
    population_total: float | None = None
    drivers: list[dict[str, Any]] | None = None
    hotspots: list[dict[str, Any]] | None = None
    notes: list[str]


# ----------------------------------------------------------------------------- scene picker
class ScenePass(BaseModel):
    id: str
    date: date
    platform: str | None
    cloud_cover: float | None = Field(description="Scene cloud cover, % (whole scene, not only the city)")
    coverage: float = Field(description="Share of the city boundary inside the scene footprint")
    usable: bool = Field(description="Covers the city (≥95 %) and has every needed band")
    downloaded: bool


class SceneList(BaseModel):
    dataset: str
    collection: str
    start: date
    end: date
    passes: list[ScenePass]
    note: str

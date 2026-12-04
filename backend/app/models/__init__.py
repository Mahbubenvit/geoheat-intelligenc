"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from app.db.base import Base
from app.models.analysis import AnalysisJob, Report, User, VulnerabilityResult
from app.models.observations import (
    GreenSpace,
    PopulationGrid,
    SatelliteObservation,
    TemperatureStatistics,
    VegetationStatistics,
)
from app.models.projects import Project
from app.models.reference import AnalysisArea, City, Country, DataSource

__all__ = [
    "AnalysisArea",
    "AnalysisJob",
    "Base",
    "City",
    "Country",
    "DataSource",
    "GreenSpace",
    "PopulationGrid",
    "Project",
    "Report",
    "SatelliteObservation",
    "TemperatureStatistics",
    "User",
    "VegetationStatistics",
    "VulnerabilityResult",
]

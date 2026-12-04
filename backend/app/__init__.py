"""GeoHeat Intelligence backend."""

import os
import sys
from pathlib import Path

__version__ = "0.1.0"


def _drop_foreign_geo_data_paths() -> list[str]:
    """Ignore PROJ/GDAL data directories that belong to another Python installation.

    Conda's base environment exports PROJ_LIB/PROJ_DATA/GDAL_DATA pointing at its
    own (often older) databases. The rasterio/pyproj wheels in this project bundle
    matching data, and a foreign proj.db breaks every CRS lookup ("EPSG code is
    unknown … DATABASE.LAYOUT.VERSION.MINOR"). Set GEOHEAT_KEEP_GEO_DATA_ENV=1 to
    keep them deliberately.
    """
    if os.environ.get("GEOHEAT_KEEP_GEO_DATA_ENV") == "1":
        return []
    prefix = Path(sys.prefix).resolve()
    dropped = []
    for var in ("PROJ_LIB", "PROJ_DATA", "GDAL_DATA"):
        value = os.environ.get(var)
        if not value:
            continue
        try:
            inside = Path(value).resolve().is_relative_to(prefix)
        except OSError:
            inside = False
        if not inside:
            os.environ.pop(var)
            dropped.append(f"{var}={value}")
    return dropped


DROPPED_GEO_ENV = _drop_foreign_geo_data_paths()  # must run before rasterio/pyproj are imported

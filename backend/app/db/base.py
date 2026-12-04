"""Declarative base with a deterministic constraint-naming convention.

Stable names matter: Alembic migrations, error handling in the API
(e.g. mapping a CHECK violation back to a field) and tests all refer to
constraints by name.
"""

from datetime import datetime

from sqlalchemy import DateTime, MetaData, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

#: All geometries are stored in WGS 84 (EPSG:4326). Areas and distances are
#: computed either on the ellipsoid (``geometry::geography``) in SQL or in a
#: local UTM zone in Python (see ``app.gis.crs``) – never in degrees.
STORAGE_SRID = 4326


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class CreatedAtMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

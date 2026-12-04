"""Shared response shapes: pagination envelope and GeoJSON (RFC 7946)."""

from __future__ import annotations

from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int = Field(description="Total matching items, ignoring limit/offset")
    limit: int
    offset: int


class Feature(BaseModel):
    type: Literal["Feature"] = "Feature"
    id: int | str | None = None
    geometry: dict[str, Any] | None
    properties: dict[str, Any]


class FeatureCollection(BaseModel):
    """GeoJSON FeatureCollection. Coordinates are WGS 84 lon/lat (EPSG:4326).

    ``metadata`` is a foreign member (allowed by RFC 7946 §6.1) carrying
    pagination, provenance and the ``is_sample`` flag for the collection.
    """

    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[Feature]
    metadata: dict[str, Any] = Field(default_factory=dict)


class Message(BaseModel):
    message: str

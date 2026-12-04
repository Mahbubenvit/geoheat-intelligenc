"""Dataset catalogue (``data_sources``): provenance and licensing for every input."""

from typing import Annotated

from fastapi import APIRouter, Query, Response, status
from sqlalchemy import func, or_, select

from app.api.deps import AdminUser, DbSession, Pagination
from app.core.errors import AppError, not_found
from app.models import DataSource
from app.schemas.common import Page
from app.schemas.domain import DataSourceCreate, DataSourceOut, DataSourceUpdate
from app.services.places import like_prefix

router = APIRouter(prefix="/datasets", tags=["datasets"])


@router.get("", response_model=Page[DataSourceOut])
def list_datasets(
    db: DbSession, page: Pagination, response: Response,
    q: Annotated[str | None, Query(max_length=100, description="Match name, provider or dataset")] = None,
    license: Annotated[str | None, Query(max_length=100, description="Substring of the licence")] = None,
):
    stmt = select(DataSource)
    if q:
        like = "%" + like_prefix(q.lower())
        stmt = stmt.where(or_(*(func.lower(c).like(like, escape="\\")
                                for c in (DataSource.name, DataSource.provider, DataSource.dataset_name))))
    if license:
        stmt = stmt.where(func.lower(DataSource.license).like("%" + like_prefix(license.lower()), escape="\\"))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(DataSource.name).limit(page.limit).offset(page.offset)).all()
    response.headers["Cache-Control"] = "public, max-age=300"
    return Page(items=items, total=total, limit=page.limit, offset=page.offset)


@router.get("/{dataset_id}", response_model=DataSourceOut)
def get_dataset(dataset_id: int, db: DbSession):
    ds = db.get(DataSource, dataset_id)
    if ds is None:
        raise not_found("Dataset", dataset_id)
    return ds


@router.post("", response_model=DataSourceOut, status_code=status.HTTP_201_CREATED)
def create_dataset(body: DataSourceCreate, _: AdminUser, db: DbSession):
    if db.scalar(select(DataSource.id).where(DataSource.name == body.name)):
        raise AppError(409, "conflict", f"Dataset '{body.name}' already exists")
    ds = DataSource(**body.model_dump(exclude={"metadata"}), metadata_=body.metadata)
    db.add(ds)
    db.commit()
    db.refresh(ds)
    return ds


@router.patch("/{dataset_id}", response_model=DataSourceOut)
def update_dataset(dataset_id: int, body: DataSourceUpdate, _: AdminUser, db: DbSession):
    ds = db.get(DataSource, dataset_id)
    if ds is None:
        raise not_found("Dataset", dataset_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(ds, "metadata_" if field == "metadata" else field, value)
    db.commit()
    db.refresh(ds)
    return ds

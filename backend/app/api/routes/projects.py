"""Projects: a user's workspace for one city, with uploaded analysis areas.

Access: owners and admins can read and modify a project; anyone can read a
project marked ``is_public``. Creating projects and uploading areas requires
the **analyst** role.
"""

from typing import Annotated

from fastapi import APIRouter, File, Query, Response, UploadFile, status
from shapely import wkb
from shapely.geometry import Point
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import AnalystUser, CurrentUser, DbSession, OptionalUser, Pagination
from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.core.security import ROLE_RANK
from app.models import AnalysisArea, City, Project, User
from app.schemas.common import Feature, FeatureCollection, Page
from app.schemas.domain import AreaOut, AreaUploadResult, ProjectCreate, ProjectOut, ProjectUpdate
from app.services.geo import geojson_expr, load_geojson, parse_area_upload
from app.services.places import ensure_city

router = APIRouter(prefix="/projects", tags=["projects"])

ALLOWED_UPLOAD_TYPES = {"application/geo+json", "application/json", "application/octet-stream", "text/plain", ""}


def _is_admin(user: User | None) -> bool:
    return user is not None and ROLE_RANK[user.role] >= ROLE_RANK["admin"]


def get_project(db: Session, project_id: int, user: User | None, *, write: bool = False) -> Project:
    """Load a project the user may see (or modify, when write=True).
    Returns 404 rather than 403 for private projects of others, so ids don't leak."""
    project = db.get(Project, project_id)
    if project is None:
        raise not_found("Project", project_id)
    owner_or_admin = user is not None and (project.owner_id == user.id or _is_admin(user))
    if write and not owner_or_admin:
        if project.is_public:
            raise AppError(403, "forbidden", "Only the owner or an admin can modify this project")
        raise not_found("Project", project_id)
    if not write and not (project.is_public or owner_or_admin):
        raise not_found("Project", project_id)
    return project


def _area_count(db: Session, project_id: int) -> int:
    return db.scalar(select(func.count()).where(AnalysisArea.project_id == project_id)) or 0


def _out(db: Session, p: Project) -> ProjectOut:
    return ProjectOut.model_validate(p).model_copy(update={"area_count": _area_count(db, p.id)})


@router.get("", response_model=Page[ProjectOut])
def list_projects(
    user: CurrentUser, db: DbSession, page: Pagination,
    city_id: Annotated[int | None, Query(gt=0)] = None,
    scope: Annotated[str, Query(pattern="^(mine|public|all)$",
                                description="mine | public | all (all = admin only)")] = "mine",
):
    stmt = select(Project)
    if scope == "mine":
        stmt = stmt.where(Project.owner_id == user.id)
    elif scope == "public":
        stmt = stmt.where(Project.is_public.is_(True))
    elif not _is_admin(user):
        raise AppError(403, "forbidden", "scope=all requires the admin role")
    if city_id:
        stmt = stmt.where(Project.city_id == city_id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Project.updated_at.desc(), Project.id.desc())
                      .limit(page.limit).offset(page.offset)).all()
    return Page(items=[_out(db, p) for p in rows], total=total, limit=page.limit, offset=page.offset)


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, user: AnalystUser, db: DbSession):
    ensure_city(db, body.city_id)
    if db.scalar(select(Project.id).where(Project.owner_id == user.id, Project.name == body.name)):
        raise AppError(409, "conflict", f"You already have a project named '{body.name}'")
    project = Project(owner_id=user.id, **body.model_dump())
    db.add(project)
    db.commit()
    db.refresh(project)
    return _out(db, project)


@router.get("/{project_id}", response_model=ProjectOut)
def read_project(project_id: int, user: OptionalUser, db: DbSession):
    return _out(db, get_project(db, project_id, user))


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(project_id: int, body: ProjectUpdate, user: CurrentUser, db: DbSession):
    project = get_project(db, project_id, user, write=True)
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(project, field, value.strip() if field == "name" and value else value)
    db.commit()
    db.refresh(project)
    return _out(db, project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: int, user: CurrentUser, db: DbSession):
    """Deletes the project and its analysis areas (and their UHVI rows). Jobs are kept
    for audit, with `project_id` set to null."""
    db.delete(get_project(db, project_id, user, write=True))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ----------------------------------------------------------------------------- areas
@router.get("/{project_id}/areas", response_model=FeatureCollection)
def list_areas(project_id: int, user: OptionalUser, db: DbSession):
    project = get_project(db, project_id, user)
    rows = db.execute(
        select(AnalysisArea, geojson_expr(AnalysisArea.boundary_geometry).label("gj"))
        .where(AnalysisArea.project_id == project.id).order_by(AnalysisArea.id)
    ).all()
    return FeatureCollection(
        features=[Feature(id=a.id, geometry=load_geojson(gj), properties={
            "name": a.name, "area_type": a.area_type, "area_km2": round(a.area_km2, 4)}) for a, gj in rows],
        metadata={"total": len(rows), "project_id": project.id, "city_id": project.city_id, "crs": "EPSG:4326"},
    )


@router.post("/{project_id}/areas", response_model=AreaUploadResult, status_code=status.HTTP_201_CREATED)
async def upload_areas(
    project_id: int, user: AnalystUser, db: DbSession,
    file: Annotated[UploadFile, File(description="GeoJSON (RFC 7946, WGS 84) with Polygon/MultiPolygon "
                                                 "features; `properties.name` names each area")],
    area_type: Annotated[str, Query(pattern="^(district|neighbourhood|custom)$")] = "custom",
):
    """Upload analysis areas (neighbourhoods, districts, custom zones).

    Validation: file size and feature-count limits, JSON/GeoJSON structure, WGS 84
    coordinates, polygon types, geometry validity (self-intersections are repaired
    with a warning), maximum area, location in/near the project's city, unique
    names. Either every feature is saved or none is.
    """
    project = get_project(db, project_id, user, write=True)
    s = get_settings()
    if (file.content_type or "") not in ALLOWED_UPLOAD_TYPES:
        raise AppError(415, "unsupported_media_type", f"Expected GeoJSON, got {file.content_type}")
    raw = await file.read(s.max_upload_bytes + 1)
    if len(raw) > s.max_upload_bytes:
        raise AppError(413, "file_too_large", f"File exceeds {s.max_upload_bytes // 1024} KiB limit")

    city = db.get(City, project.city_id)
    boundary = wkb.loads(bytes(city.geometry.data)) if city.geometry is not None else None
    parsed = parse_area_upload(raw, city_point=Point(city.longitude, city.latitude), city_boundary=boundary,
                               max_features=s.max_upload_features, max_area_km2=s.max_upload_area_km2)

    existing = set(db.scalars(select(AnalysisArea.name).where(AnalysisArea.project_id == project.id)))
    clashes = sorted(existing & {a.name for a in parsed.areas})
    if clashes:
        raise AppError(409, "conflict", "Area names already exist in this project", details=clashes)

    created = []
    for a in parsed.areas:
        area = AnalysisArea(city_id=project.city_id, project_id=project.id, name=a.name,
                            area_type=area_type, boundary_geometry=f"SRID=4326;{a.geometry.wkt}")
        db.add(area)
        created.append(area)
    db.flush()
    out = [AreaOut(id=x.id, name=x.name, area_type=x.area_type, area_km2=round(y.area_km2, 4))
           for x, y in zip(created, parsed.areas, strict=True)]
    project.updated_at = func.now()
    db.commit()
    return AreaUploadResult(created=out, warnings=parsed.warnings)


@router.delete("/{project_id}/areas/{area_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_area(project_id: int, area_id: int, user: CurrentUser, db: DbSession):
    project = get_project(db, project_id, user, write=True)
    area = db.get(AnalysisArea, area_id)
    if area is None or area.project_id != project.id:
        raise not_found("Area", area_id)
    db.delete(area)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

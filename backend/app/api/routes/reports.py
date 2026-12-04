"""Reports: generate a PDF/JSON summary for one city or a comparison, then download it."""

from pathlib import Path
from urllib.parse import unquote, urlparse

from fastapi import APIRouter, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, Pagination
from app.api.routes.projects import _is_admin
from app.core.config import get_settings
from app.core.errors import AppError, not_found
from app.models import Report, User
from app.schemas.common import Page
from app.schemas.domain import ReportOut, ReportRequest
from app.services import reports, stats
from app.services.places import ensure_city

router = APIRouter(prefix="/reports", tags=["reports"])


def _out(r: Report) -> ReportOut:
    return ReportOut(id=r.id, user_id=r.user_id, city_id=r.city_id, title=r.title, report_type=r.report_type,
                     format=r.parameters.get("format", "pdf"), download_url=f"/api/reports/{r.id}/download",
                     created_at=r.created_at)


def _get_report(db, report_id: int, user: User) -> Report:
    r = db.get(Report, report_id)
    if r is None or not (_is_admin(user) or r.user_id == user.id):
        raise not_found("Report", report_id)
    return r


@router.post("/generate", response_model=ReportOut, status_code=status.HTTP_201_CREATED)
def generate_report(body: ReportRequest, user: CurrentUser, db: DbSession):
    """Build a report from stored results (synchronous, a few seconds with maps).

    * `city_summary` – key findings, UHVI and temperature maps, charts, indicators, scenes used;
    * `action_plan` – Climate Action Planner: priority zones and typical measures;
    * `city_comparison` – indicator table and charts; adds `compare_city_ids` to `city_id`."""
    city = ensure_city(db, body.city_id)
    ids = [body.city_id] + [i for i in dict.fromkeys(body.compare_city_ids) if i != body.city_id]
    names = [city.name] + [stats.city_statistics(db, i)["city_name"] for i in ids[1:]]
    default = {"city_summary": f"Urban heat summary – {city.name}",
               "action_plan": f"Heat action plan – {city.name}",
               "city_comparison": "City comparison – " + ", ".join(names)}[body.report_type]
    title = (body.title or default).strip()[:300]
    path, info = reports.generate(db, body.report_type, body.format, title, ids)
    report = Report(user_id=user.id, city_id=body.city_id, title=title, report_type=body.report_type,
                    file_url=path.resolve().as_uri(),
                    parameters={"format": body.format, "city_ids": ids,
                                "contains_sample_data": bool(info.get("contains_sample_data"))})
    db.add(report)
    db.commit()
    db.refresh(report)
    return _out(report)


@router.get("", response_model=Page[ReportOut])
def list_reports(user: CurrentUser, db: DbSession, page: Pagination):
    stmt = select(Report) if _is_admin(user) else select(Report).where(Report.user_id == user.id)
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Report.created_at.desc(), Report.id.desc())
                      .limit(page.limit).offset(page.offset)).all()
    return Page(items=[_out(r) for r in rows], total=total, limit=page.limit, offset=page.offset)


@router.get("/{report_id}", response_model=ReportOut)
def get_report(report_id: int, user: CurrentUser, db: DbSession):
    return _out(_get_report(db, report_id, user))


@router.get("/{report_id}/download", response_class=FileResponse,
            responses={200: {"content": {"application/pdf": {}, "application/json": {}}}})
def download_report(report_id: int, user: CurrentUser, db: DbSession):
    r = _get_report(db, report_id, user)
    root = get_settings().report_storage_dir.resolve()
    path = Path(unquote(urlparse(r.file_url).path)).resolve()
    # Only serve files from the report directory, whatever the stored URL says.
    if root not in path.parents or not path.is_file():
        raise AppError(410, "report_file_missing", "The report file is no longer available; generate it again")
    fmt = r.parameters.get("format", "pdf")
    return FileResponse(path, media_type="application/pdf" if fmt == "pdf" else "application/json",
                        filename=f"geoheat-report-{r.id}.{fmt}")

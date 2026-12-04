"""Consistent JSON error envelope: {"error": {"code", "message", "details"?, "request_id"}}."""

from __future__ import annotations

import logging
import re

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("geoheat.errors")


class AppError(Exception):
    """Raise from services/routes for expected, user-facing failures."""

    def __init__(self, status_code: int, code: str, message: str, details: object | None = None):
        self.status_code, self.code, self.message, self.details = status_code, code, message, details


def not_found(what: str, ident: object) -> AppError:
    return AppError(404, "not_found", f"{what} {ident} not found")


def _body(request: Request, code: str, message: str, details: object | None = None) -> dict:
    err = {"code": code, "message": message, "request_id": getattr(request.state, "request_id", None)}
    if details is not None:
        err["details"] = details
    return {"error": err}


_CONSTRAINT_RE = re.compile(r'constraint "([^"]+)"')


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError):
        return JSONResponse(_body(request, exc.code, exc.message, exc.details), status_code=exc.status_code)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        code = {401: "unauthorized", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
                429: "rate_limited"}.get(exc.status_code, "http_error")
        return JSONResponse(_body(request, code, str(exc.detail)), status_code=exc.status_code,
                            headers=getattr(exc, "headers", None))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        details = [
            {"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")}
            for e in exc.errors()
        ]
        return JSONResponse(_body(request, "validation_error", "Request validation failed", details),
                            status_code=422)

    @app.exception_handler(IntegrityError)
    async def _integrity_error(request: Request, exc: IntegrityError):
        # Database constraints are the last line of validation; report which one fired.
        m = _CONSTRAINT_RE.search(str(exc.orig))
        constraint = m.group(1) if m else None
        status, code = (409, "conflict") if constraint and constraint.startswith(("uq_", "pk_")) else (422, "constraint_violation")
        if constraint and constraint.startswith("fk_"):
            status, code = 409, "reference_conflict"
        return JSONResponse(_body(request, code, "Database constraint violated", {"constraint": constraint}),
                            status_code=status)

    @app.exception_handler(DBAPIError)
    async def _db_error(request: Request, exc: DBAPIError):
        log.exception("database error", extra={"request_id": getattr(request.state, "request_id", None)})
        return JSONResponse(_body(request, "database_error", "Database error"), status_code=503)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):  # pragma: no cover - safety net
        log.exception("unhandled error")
        return JSONResponse(_body(request, "internal_error", "Internal server error"), status_code=500)

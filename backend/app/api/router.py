"""Aggregates all API routers under /api."""

from fastapi import APIRouter

from app.api.routes import analysis, auth, datasets, places, projects, reports, results, users

api_router = APIRouter(prefix="/api")
for module in (auth, users, places, results, datasets, projects, analysis, reports):
    api_router.include_router(module.router)

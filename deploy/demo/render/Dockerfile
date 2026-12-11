# GeoHeat Intelligence API for Render's free web service (build context: the repository root).
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 appuser
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY --chown=appuser:appuser backend/app ./app
COPY --chown=appuser:appuser backend/alembic ./alembic
COPY --chown=appuser:appuser backend/alembic.ini ./
COPY --chown=appuser:appuser backend/scripts ./scripts
COPY --chown=appuser:appuser deploy/demo/data/rasters /app/data/rasters
RUN mkdir -p /app/data/reports /app/data/cache && chown -R appuser:appuser /app/data
USER appuser
# Demo: no background worker, no daily satellite update, no live data downloads.
# GEOHEAT_DATABASE_URL and GEOHEAT_SECRET_KEY are set in the Render dashboard (see render.yaml).
ENV GEOHEAT_ENVIRONMENT=production \
    GEOHEAT_DATA_CACHE_DIR=/app/data/cache \
    GEOHEAT_HTTP_CACHE_DIR=/app/data/cache/http \
    GEOHEAT_REPORT_STORAGE_DIR=/app/data/reports \
    GEOHEAT_RASTER_STORAGE_URL=file:///app/data/rasters \
    GEOHEAT_WORKER_IN_PROCESS=false \
    GEOHEAT_HISTORY_AUTO_UPDATE=false \
    WEB_CONCURRENCY=1
# Render tells the service which port to use in $PORT.
CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000} --proxy-headers --forwarded-allow-ips "*"

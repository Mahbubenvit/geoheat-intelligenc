# GeoHeat Intelligence API / worker image.
#   docker build --target prod -t geoheat-api ./backend     (production, default)
#   docker build --target dev  -t geoheat-api-dev ./backend (adds pytest, ruff; used by docker-compose.yml)
#
# rasterio / geopandas / pyproj ship manylinux wheels with GDAL & PROJ bundled,
# so no system GDAL is needed. The rasterio wheel still loads the system libexpat,
# which the slim image does not include. postgresql-client provides pg_dump/psql.

FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends libexpat1 postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 appuser
WORKDIR /app
COPY requirements.txt ./
RUN pip install -r requirements.txt

# --- development: dev tools, code mounted from the host ---------------------------
FROM base AS dev
COPY requirements-dev.txt ./
RUN pip install -r requirements-dev.txt
COPY . .
RUN mkdir -p /app/data && chown -R appuser /app
USER appuser
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# --- production: application code only, non-root, migrations on start ------------
FROM base AS prod
COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser alembic ./alembic
COPY --chown=appuser:appuser alembic.ini ./
COPY --chown=appuser:appuser scripts ./scripts
COPY --chown=appuser:appuser docker/entrypoint.sh /usr/local/bin/entrypoint.sh
# /app/data holds rasters, reports and caches; a named volume mounted here inherits this owner.
RUN mkdir -p /app/data/rasters /app/data/reports /app/data/cache && chown -R appuser:appuser /app/data \
    && chmod 0755 /usr/local/bin/entrypoint.sh
USER appuser
ENV GEOHEAT_ENVIRONMENT=production \
    GEOHEAT_DATA_CACHE_DIR=/app/data/cache \
    GEOHEAT_HTTP_CACHE_DIR=/app/data/cache/http \
    GEOHEAT_REPORT_STORAGE_DIR=/app/data/reports \
    GEOHEAT_RASTER_STORAGE_URL=file:///app/data/rasters \
    GEOHEAT_WORKER_IN_PROCESS=false \
    WEB_CONCURRENCY=2
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health', timeout=4)"
ENTRYPOINT ["entrypoint.sh"]
# --proxy-headers: client IPs (rate limiting, logs) come from the reverse proxy's X-Forwarded-For.
# The API port is only reachable inside the Docker network, so trusting the proxy is safe.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]

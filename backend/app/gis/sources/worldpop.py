"""Gridded population from WorldPop (University of Southampton), CC BY 4.0.

The WorldPop REST API lists per-country rasters; we take the most recent year
of the "Global per country 2000-2020" 100 m product (alias ``wpgp``) and read
only the window covering the city over HTTP (GDAL /vsicurl/ range requests).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from app.core.config import get_settings
from app.gis.sources.http import SourceError, cached_json

DEFAULT_ALIAS = "wpgp"
MAX_DOWNLOAD_BYTES = 3 * 1024**3   # 3 GiB safety limit
log = logging.getLogger("geoheat.worldpop")


@dataclass
class PopulationRaster:
    url: str
    year: int
    title: str
    doi: str | None
    citation: str | None
    license: str | None


def https_url(url: str) -> str:
    """WorldPop lists FTP links; the same files are served over HTTPS."""
    for prefix in ("ftp://ftp.worldpop.org.uk", "ftp://ftp.worldpop.org"):
        if url.startswith(prefix):
            return "https://data.worldpop.org" + url[len(prefix):]
    return url


def find_population_raster(client: httpx.Client, iso3: str, year: int | None = None,
                           alias: str = DEFAULT_ALIAS) -> PopulationRaster:
    base = get_settings().worldpop_api_url.rstrip("/")
    payload = cached_json(client, "GET", f"{base}/{alias}", namespace="worldpop", params={"iso3": iso3.upper()})
    entries = [e for e in payload.get("data", []) if e.get("files")]
    if not entries:
        raise SourceError(f"WorldPop has no '{alias}' rasters for {iso3}")
    def _year(e: dict) -> int:
        try:
            return int(e.get("popyear"))
        except (TypeError, ValueError):
            return -1
    if year is not None:
        entries = [e for e in entries if _year(e) == year]
        if not entries:
            raise SourceError(f"WorldPop '{alias}' has no {year} raster for {iso3}")
    best = max(entries, key=_year)
    tif = next((f for f in best["files"] if f.lower().endswith((".tif", ".tiff"))), best["files"][0])
    return PopulationRaster(url=https_url(tif), year=_year(best), title=best.get("title", ""),
                            doi=best.get("doi"), citation=best.get("citation"), license=best.get("license"))


def download_raster(client: httpx.Client, url: str, cache_dir: Path,
                    progress: Callable[[str], None] = lambda _: None) -> Path:
    """Download a whole raster once (for servers without HTTP range support) and
    cache it; later runs reuse the file. Written atomically via a .part file."""
    name = Path(url.split("?")[0]).name or "raster.tif"
    digest = hashlib.sha256(url.encode()).hexdigest()[:10]
    dest = cache_dir / f"{digest}_{name}"
    if dest.exists() and dest.stat().st_size > 0:
        progress(f"Population: using cached download {dest.name} ({dest.stat().st_size / 1e6:.0f} MB)")
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        with client.stream("GET", url, timeout=httpx.Timeout(600.0, connect=30.0)) as resp:
            if resp.status_code >= 400:
                raise SourceError(f"Download of {url} failed: HTTP {resp.status_code}")
            total = int(resp.headers.get("Content-Length") or 0)
            if total > MAX_DOWNLOAD_BYTES:
                raise SourceError(f"{name} is {total / 1e9:.1f} GB – larger than the {MAX_DOWNLOAD_BYTES / 1e9:.0f} GB limit")
            progress(f"Population: server has no range support – downloading {name}"
                     + (f" ({total / 1e6:.0f} MB) once; it is cached for later runs" if total else ""))
            done, next_report = 0, 0.25
            with part.open("wb") as fh:
                for chunk in resp.iter_bytes(1024 * 1024):
                    fh.write(chunk)
                    done += len(chunk)
                    if done > MAX_DOWNLOAD_BYTES:
                        raise SourceError(f"{name} exceeds the download limit")
                    if total and done / total >= next_report:
                        progress(f"Population: downloaded {done / 1e6:.0f}/{total / 1e6:.0f} MB")
                        next_report += 0.25
    except httpx.HTTPError as exc:
        part.unlink(missing_ok=True)
        raise SourceError(f"Download of {url} failed: {exc.__class__.__name__}: {exc}") from exc
    except SourceError:
        part.unlink(missing_ok=True)
        raise
    part.replace(dest)
    return dest

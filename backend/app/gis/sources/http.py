"""Polite HTTP access to public services: identifying User-Agent, per-host rate
limits and an on-disk response cache (required by the OSM Nominatim policy)."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from app import __version__
from app.core.config import get_settings

log = logging.getLogger("geoheat.http")

#: Minimum seconds between requests per host. Nominatim: max 1 req/s (policy).
MIN_INTERVAL = {"nominatim.openstreetmap.org": 1.1, "overpass-api.de": 2.0}

_last_call: dict[str, float] = {}
_lock = threading.Lock()


class SourceError(RuntimeError):
    """A data source failed or returned something unusable (message is user-facing)."""


class ConfigurationError(SourceError):
    """Local configuration prevents the request; retrying another source won't help."""


#: OpenStreetMap services that require an identifying User-Agent with a contact.
OSM_HOSTS = {"nominatim.openstreetmap.org", "overpass-api.de"}
PLACEHOLDER_DOMAINS = ("example.com", "example.org", "example.net")


def contact_email() -> str | None:
    c = (get_settings().contact_email or "").strip()
    if not c or "@" not in c or c.lower().endswith(PLACEHOLDER_DOMAINS):
        return None
    return c


def user_agent() -> str:
    """e.g. 'GeoHeat-Intelligence/0.1.0 (contact: jane@uni-dresden.de)' – OSM's usage
    policies require an application name plus a way to reach the operator."""
    c = contact_email()
    return f"GeoHeat-Intelligence/{__version__} (contact: {c})" if c else f"GeoHeat-Intelligence/{__version__}"


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    s = get_settings()
    return httpx.Client(
        headers={"User-Agent": user_agent(), "Accept": "application/json"},
        timeout=httpx.Timeout(s.http_timeout_seconds, connect=20.0),
        follow_redirects=True,
        transport=transport,
    )


def _throttle(url: str) -> None:
    host = urlparse(url).hostname or ""
    gap = MIN_INTERVAL.get(host, 0.0)
    if not gap:
        return
    with _lock:
        wait = _last_call.get(host, 0.0) + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call[host] = time.monotonic()


def _cache_path(namespace: str, key: str) -> Path:
    digest = hashlib.sha256(key.encode()).hexdigest()[:24]
    return get_settings().http_cache_dir / namespace / f"{digest}.json"


def cached_json(
    client: httpx.Client, method: str, url: str, *, namespace: str, params: dict | None = None,
    data: dict | None = None, use_cache: bool = True,
) -> Any:
    """GET/POST returning JSON, cached on disk by (method, url, params, data)."""
    key = json.dumps([method, url, params, data], sort_keys=True)
    path = _cache_path(namespace, key)
    if use_cache and path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    host = urlparse(url).hostname or ""
    if host in OSM_HOSTS and contact_email() is None:
        raw = (get_settings().contact_email or "").strip()
        raise ConfigurationError(
            "OpenStreetMap services require a real contact e-mail in the User-Agent, but "
            f"GEOHEAT_CONTACT_EMAIL is {repr(raw) if raw else 'not set'}. Put your own address in .env, "
            "e.g. GEOHEAT_CONTACT_EMAIL=jane.doe@uni-example.de (example.* placeholders are rejected).")
    _throttle(url)
    try:
        # Set per request, so the identifying User-Agent is sent whatever client is used.
        resp = client.request(method, url, params=params, data=data,
                              headers={"User-Agent": user_agent(), "Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise SourceError(f"{urlparse(url).hostname} unreachable: {exc.__class__.__name__}: {exc}") from exc
    if resp.status_code == 429:
        raise SourceError(f"{urlparse(url).hostname} rate limit reached (HTTP 429); try again in a few minutes")
    if resp.status_code == 403 and host in OSM_HOSTS:
        raise SourceError(
            f"{host} refused access (HTTP 403). It blocks clients it cannot identify – check that "
            f"GEOHEAT_CONTACT_EMAIL is your real address (User-Agent sent: '{resp.request.headers.get('User-Agent')}'), "
            "and wait if you made many requests recently.")
    if resp.status_code >= 400:
        raise SourceError(f"{urlparse(url).hostname} returned HTTP {resp.status_code}: {resp.text[:200]}")
    try:
        payload = resp.json()
    except ValueError as exc:
        raise SourceError(f"{urlparse(url).hostname} returned non-JSON content") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return payload

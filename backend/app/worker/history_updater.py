"""Once a day, add new satellite passes for every city that already has history
(start one with ``python -m scripts.backfill``). Runs beside the job worker, so it only
works while that is running; after a break it catches up from where it left off."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import text

from app.db.session import SessionLocal
from app.services import history, ingest

log = logging.getLogger("geoheat.history")

EVERY = timedelta(hours=24)
LOOK_BACK = timedelta(days=30)      # images are published late, and failed passes get retried
WAKE_SECONDS = 3600                 # how often to see whether a check is due
FIRST_WAIT_SECONDS = 30             # let the application finish starting


def _state_path(city_code: str):
    return history.history_path(city_code).with_name("state.json")


def update_city(city_id: int, city_code: str, sources: ingest.Sources, now: datetime) -> dict[str, int] | None:
    """Check one city if it is due. Returns the counts, or None if nothing had to be done."""
    records = history.read(city_code)
    if not records:
        return None
    path = _state_path(city_code)
    checked = datetime.fromisoformat(json.loads(path.read_text())["checked_at"]) if path.is_file() else None
    if checked and now - checked < EVERY:
        return None
    since = checked.date() if checked else date.fromisoformat(max(r["date"] for r in records))
    with SessionLocal() as db:
        counts = history.backfill(db, city_id, sources, start=since - LOOK_BACK, end=now.date(), progress=log.info)
    path.write_text(json.dumps({"checked_at": now.isoformat()}))   # only after a completed check
    return counts


def update_all(make_sources: Callable[[], ingest.Sources] = ingest.Sources, now: datetime | None = None) -> dict[str, dict]:
    now = now or datetime.now(UTC)
    with SessionLocal() as db:
        cities = db.execute(text("SELECT id, city_code FROM cities WHERE geometry IS NOT NULL ORDER BY id")).all()
    done = {}
    for city_id, code in cities:
        if not history.history_path(code).is_file():
            continue
        sources = make_sources()
        try:
            counts = update_city(city_id, code, sources, now)
            if counts is not None:
                done[code] = counts
                log.info("history of %s updated: %s", code, counts)
        except Exception:       # offline or the catalogue is down: try again at the next wake-up
            log.exception("history update of %s failed", code)
        finally:
            sources.http.close()
    return done


class HistoryUpdater(threading.Thread):
    def __init__(self) -> None:
        super().__init__(name="geoheat-history", daemon=True)
        self._stop_event = threading.Event()

    def run(self) -> None:
        wait = FIRST_WAIT_SECONDS
        while not self._stop_event.wait(wait):
            try:
                update_all()
            except Exception:
                log.exception("history update failed")
            wait = WAKE_SECONDS

    def stop(self) -> None:
        # A running download is not waited for: every finished pass is already saved.
        self._stop_event.set()

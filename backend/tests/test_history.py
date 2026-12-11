"""Year-round history: measured from real clipped GeoTIFFs, kept apart from the analysis."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text

from app.services import history, ingest
from app.worker import history_updater
from tests.shared_fixtures import dresden_city_id as _dresden


def _observations(db, cid) -> int:
    return db.execute(text("SELECT count(*) FROM satellite_observations WHERE city_id = :c"), {"c": cid}).scalar_one()


def test_backfill_records_passes_without_touching_the_database(db, sources, client, monkeypatch):
    # The fake Sentinel-2 bands leave about half the pixels usable after the reflectance offset.
    monkeypatch.setattr(history, "MIN_VALID", 0.3)
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, sources)
    before = _observations(db, cid)
    # The fake catalogue returns every item for any period, so search a single month.
    period = {"start": date(2025, 7, 1), "end": date(2025, 7, 31)}
    first = history.backfill(db, cid, sources, **period)
    assert first["added"] == 3 and first["failed"] == 0        # 2 Landsat passes, 1 Sentinel-2
    assert _observations(db, cid) == before

    rows = client.get(f"/api/cities/{cid}/history").json()
    assert [r["date"] for r in rows] == sorted((r["date"] for r in rows), reverse=True)
    assert {r["kind"] for r in rows} == {"temperature", "vegetation"}
    assert all(r["mean_lst_c"] is not None for r in rows if r["kind"] == "temperature")

    again = history.backfill(db, cid, sources, **period)      # resumable: nothing is repeated
    assert again["added"] == 0 and again["already_done"] == 3


def test_months_cover_the_period_exactly():
    assert list(history._months(date(2025, 12, 5), date(2026, 2, 3))) == [
        (date(2025, 12, 5), date(2025, 12, 31)), (date(2026, 1, 1), date(2026, 1, 31)),
        (date(2026, 2, 1), date(2026, 2, 3))]


def test_history_is_empty_before_backfill(client):
    cid = client.get("/api/cities/search", params={"q": "tokyo"}).json()[0]["id"]
    assert client.get(f"/api/cities/{cid}/history").json() == []


def test_daily_update_adds_new_passes_once_a_day(db, sources, monkeypatch):
    monkeypatch.setattr(history, "MIN_VALID", 0.3)
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, sources)
    history.history_path("DEU-DRESDEN").unlink(missing_ok=True)
    history_updater._state_path("DEU-DRESDEN").unlink(missing_ok=True)
    assert history_updater.update_all(lambda: sources, datetime(2025, 7, 31, tzinfo=UTC)) == {}   # no history yet

    history.backfill(db, cid, sources, start=date(2025, 7, 1), end=date(2025, 7, 31), limit=1)
    now = datetime(2025, 7, 31, 12, tzinfo=UTC)
    # The fake catalogue ignores the period, so one month is searched to keep the counts exact.
    monkeypatch.setattr(history, "_months", lambda start, end: [(start, end)])
    assert history_updater.update_all(lambda: sources, now)["DEU-DRESDEN"]["added"] == 2
    assert history_updater.update_all(lambda: sources, now + timedelta(hours=2)) == {}           # not due
    later = history_updater.update_all(lambda: sources, now + timedelta(days=1))["DEU-DRESDEN"]
    assert later["added"] == 0 and later["already_done"] == 3


def test_two_updates_cannot_write_at_once(db, sources):
    cid = _dresden(db)
    ingest.ingest_boundary(db, cid, sources)
    with history._only_writer("DEU-DRESDEN"), pytest.raises(ingest.IngestError, match="already being updated"):
        history.backfill(db, cid, sources, start=date(2025, 7, 1), end=date(2025, 7, 31))

"""Claim and execute queued jobs."""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text, update

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models import AnalysisJob
from app.worker.handlers import HANDLERS, JobError

log = logging.getLogger("geoheat.worker")

_CLAIM_SQL = text("""
    UPDATE analysis_jobs SET status = 'running', started_at = now()
    WHERE id = (
        SELECT id FROM analysis_jobs WHERE status = 'queued'
        ORDER BY created_at, id FOR UPDATE SKIP LOCKED LIMIT 1
    )
    RETURNING id
""")


def fail_stale_jobs() -> int:
    """Fail jobs stuck in 'running' longer than the configured limit (crashed worker)."""
    cutoff = datetime.now(UTC) - timedelta(minutes=get_settings().job_stale_after_minutes)
    with SessionLocal.begin() as db:
        res = db.execute(
            update(AnalysisJob)
            .where(AnalysisJob.status == "running", AnalysisJob.started_at < cutoff)
            .values(status="failed", completed_at=datetime.now(UTC),
                    error_message="Worker stopped before the job finished; please resubmit")
        )
        return res.rowcount or 0


def process_one() -> int | None:
    """Claim and run one queued job. Returns its id, or None if the queue was empty."""
    with SessionLocal.begin() as db:
        job_id = db.execute(_CLAIM_SQL).scalar_one_or_none()
    if job_id is None:
        return None

    log.info("job %s started", job_id)
    db = SessionLocal()
    try:
        job = db.execute(select(AnalysisJob).where(AnalysisJob.id == job_id)).scalar_one()
        handler = HANDLERS.get(job.job_type)
        if handler is None:
            raise JobError(f"No handler for job type '{job.job_type}'")
        # Handlers may commit at checkpoints (long ingestion jobs keep partial progress);
        # anything uncommitted is rolled back on failure.
        summary = handler(db, job)
        db.execute(update(AnalysisJob).where(AnalysisJob.id == job_id).values(
            status="succeeded", result_summary=summary, completed_at=datetime.now(UTC)))
        db.commit()
        log.info("job %s succeeded", job_id)
    except Exception as exc:
        db.rollback()
        message = str(exc) if isinstance(exc, JobError | ValueError) else f"{exc.__class__.__name__}: internal error"
        if not isinstance(exc, JobError | ValueError):
            log.exception("job %s crashed", job_id)
        with SessionLocal.begin() as fdb:
            fdb.execute(update(AnalysisJob).where(AnalysisJob.id == job_id).values(
                status="failed", error_message=message[:2000], completed_at=datetime.now(UTC)))
        log.info("job %s failed: %s", job_id, message)
    finally:
        db.close()
    return job_id


def drain(max_jobs: int = 1000) -> int:
    """Run queued jobs until the queue is empty (used by tests and the CLI)."""
    n = 0
    while n < max_jobs and process_one() is not None:
        n += 1
    return n


class WorkerThread(threading.Thread):
    """Polls the queue inside the API process (development / single-instance deployments)."""

    def __init__(self, poll_seconds: float):
        super().__init__(name="geoheat-worker", daemon=True)
        self.poll_seconds = poll_seconds
        self._stop_event = threading.Event()

    def run(self) -> None:
        log.info("in-process worker started")
        last_stale_check = 0.0
        while not self._stop_event.is_set():
            try:
                if time.monotonic() - last_stale_check > 60:
                    fail_stale_jobs()
                    last_stale_check = time.monotonic()
                if process_one() is None:
                    self._stop_event.wait(self.poll_seconds)
            except Exception:  # keep the loop alive across DB hiccups
                log.exception("worker loop error")
                self._stop_event.wait(self.poll_seconds)

    def stop(self, timeout: float = 10) -> None:
        self._stop_event.set()
        self.join(timeout)

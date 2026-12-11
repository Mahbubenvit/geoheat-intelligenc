"""Standalone worker:  python -m app.worker  [--once]"""

import argparse
import signal

from app.core.config import get_settings
from app.core.middleware import configure_logging
from app.worker.history_updater import HistoryUpdater
from app.worker.runner import WorkerThread, drain, fail_stale_jobs


def main() -> None:
    parser = argparse.ArgumentParser(description="GeoHeat background job worker")
    parser.add_argument("--once", action="store_true", help="process the current queue, then exit")
    args = parser.parse_args()
    s = get_settings()
    configure_logging(s.log_level)
    fail_stale_jobs()
    if args.once:
        print(f"processed {drain()} job(s)")
        return
    worker = WorkerThread(s.worker_poll_seconds)
    signal.signal(signal.SIGTERM, lambda *_: worker.stop())
    signal.signal(signal.SIGINT, lambda *_: worker.stop())
    worker.start()
    if s.history_auto_update:
        HistoryUpdater().start()   # daemon: ends with the worker
    worker.join()


if __name__ == "__main__":
    main()

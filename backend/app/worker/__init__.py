"""Background job processing backed by the ``analysis_jobs`` table.

* The API inserts a ``queued`` row and returns 202 immediately.
* A worker claims the oldest queued job with ``FOR UPDATE SKIP LOCKED`` – safe
  with any number of workers/processes – runs its handler in its own
  transaction, and records ``succeeded`` (with a ``result_summary``) or
  ``failed`` (with ``error_message``).
* Workers run either inside the API process (``GEOHEAT_WORKER_IN_PROCESS=true``,
  convenient for development) or as a separate process: ``python -m app.worker``.
* Jobs left ``running`` by a crashed worker are failed after
  ``GEOHEAT_JOB_STALE_AFTER_MINUTES`` so they never hang forever.
"""

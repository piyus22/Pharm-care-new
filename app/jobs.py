"""In-process background job runner.

Genotyping takes roughly 30 seconds to 3 minutes. v1 ran it inline in the
request handler, which holds a gunicorn worker for the whole duration and
exceeds the proxy timeout on most managed hosts, so the user sees a 502 while
the work is still running.

v2 accepts the upload, returns a job id immediately, and polls for status.

This deliberately uses threads and an in-memory store rather than Celery or
RQ: no broker to run, no second process to pay for, which is what keeps the
free-tier deployment a single container. The trade-off is that jobs do not
survive a restart and are not shared between workers -- so the container must
run a single gunicorn worker with several threads. ``deploy/`` configures
that, and ``Config.validate()`` warns if it is set up otherwise.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


class JobState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"

    @property
    def is_terminal(self) -> bool:
        return self in (JobState.DONE, JobState.ERROR)


@dataclass
class Job:
    id: str
    state: JobState = JobState.QUEUED
    #: Short human-readable description of the current step.
    step: str = "Queued"
    result: Any = None
    error: str = ""
    created_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None
    workdir: Path | None = None

    def as_dict(self) -> dict:
        payload = {
            "id": self.id,
            "state": self.state.value,
            "step": self.step,
            "elapsed": round(
                (self.finished_at or time.monotonic()) - self.created_at, 1
            ),
        }
        if self.state is JobState.ERROR:
            payload["error"] = self.error
        return payload


class JobStore:
    """Thread-safe job registry with a background reaper."""

    def __init__(self, *, max_workers: int = 2, ttl_seconds: int = 1800):
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="pgx-job"
        )
        self._ttl = ttl_seconds
        self.max_workers = max_workers

    # -- lifecycle -------------------------------------------------------

    def submit(self, func: Callable[[Job], Any]) -> Job:
        """Register a job and schedule ``func(job)`` on the pool."""
        self._reap()
        job = Job(id=uuid.uuid4().hex)
        with self._lock:
            self._jobs[job.id] = job
        self._pool.submit(self._run, job, func)
        log.info("Job %s queued (%d active)", job.id[:8], self.active_count())
        return job

    def _run(self, job: Job, func: Callable[[Job], Any]) -> None:
        """Execute a job, publishing its terminal state only after cleanup.

        The ordering here is a privacy guarantee, not a detail: the job's
        state is set to DONE or ERROR *last*, after the scratch directory
        has been removed. So whenever a caller observes a terminal state,
        the uploaded VCF is already gone from disk. Setting the state first
        would leave a window in which the UI says "Complete" while the
        user's genome is still sitting in the filesystem.
        """
        job.state = JobState.RUNNING
        job.step = "Starting"

        result: Any = None
        error = ""
        outcome = JobState.DONE

        try:
            result = func(job)
        except Exception as exc:  # noqa: BLE001 - boundary of a worker thread
            outcome = JobState.ERROR
            # Only messages written for the user reach them. Any other can hold
            # a server path or a piece of the file.
            safe = getattr(exc, "user_safe", False) and str(exc)
            error = safe or "The check did not finish. Check that the file is a valid VCF."
            log.exception("Job %s failed", job.id[:8])
        finally:
            self._cleanup_workdir(job)

        job.result = result
        job.error = error
        job.step = "Complete" if outcome is JobState.DONE else "Failed"
        job.finished_at = time.monotonic()
        job.state = outcome  # published last, on purpose

        # Results are about someone's health, so they go on time even when no
        # later submission comes to sweep them out.
        sweep = threading.Timer(self._ttl + 1, self._reap)
        sweep.daemon = True
        sweep.start()

    @staticmethod
    def _cleanup_workdir(job: Job) -> None:
        """Always remove the job's scratch space.

        v1's cleanup sat *after* its ``except`` block returned, so a failed
        request leaked the uploaded VCF, the index and the whole PyPGx output
        tree. On a free tier with ephemeral disk that fills up quickly.
        """
        if job.workdir is None:
            return
        try:
            shutil.rmtree(job.workdir, ignore_errors=True)
            log.debug("Removed workdir for job %s", job.id[:8])
        except OSError as exc:  # pragma: no cover
            log.warning("Could not remove workdir for %s: %s", job.id[:8], exc)

    # -- queries ---------------------------------------------------------

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
        return None if job is None or self._expired(job) else job

    def _expired(self, job: Job) -> bool:
        return job.finished_at is not None and time.monotonic() - job.finished_at > self._ttl

    def active_count(self) -> int:
        with self._lock:
            return sum(
                1 for j in self._jobs.values() if not j.state.is_terminal
            )

    def _reap(self) -> None:
        """Drop finished jobs past their TTL so memory stays bounded."""
        with self._lock:
            stale = [jid for jid, job in self._jobs.items() if self._expired(job)]
            for jid in stale:
                del self._jobs[jid]
        if stale:
            log.debug("Reaped %d expired job(s)", len(stale))

    def shutdown(self) -> None:  # pragma: no cover
        self._pool.shutdown(wait=False, cancel_futures=True)

"""Environment-driven configuration.

v1 hardcoded ``app.secret_key = "pimadi"`` in a file committed to a public
repository, ran with ``debug=True`` bound to ``0.0.0.0`` (the Werkzeug
debugger is remote code execution to anyone who can reach it), and fixed
``MAX_CONTENT_LENGTH`` at 5 MB while the README asked for whole-genome VCFs.

Everything here comes from the environment with safe defaults, and
:meth:`Config.validate` refuses to start an insecure production process.
"""

from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parents[1]


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError:
        log.warning("%s=%r is not an integer; using %d", name, raw, default)
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class ConfigError(RuntimeError):
    """Raised when configuration is unsafe or unusable."""


@dataclass
class Config:
    #: Flask session signing key. Generated per-process if unset, which is
    #: fine for a stateless deployment and never silently reuses a public one.
    secret_key: str = field(
        default_factory=lambda: os.environ.get("SECRET_KEY")
        or secrets.token_urlsafe(32)
    )
    debug: bool = field(default_factory=lambda: _env_bool("FLASK_DEBUG", False))
    environment: str = field(
        default_factory=lambda: os.environ.get("APP_ENV", "production")
    )

    #: Uploads. 1 GB fits an exome and many whole-genome VCFs. A 919 MB file of
    #: 4.4 million variants took 50 seconds and 234 MB of memory, because only
    #: the gene regions are kept. Hosts may allow less: Cloud Run stops a plain
    #: request at 32 MB, and there tools/slice_vcf.py is still the way.
    max_upload_mb: int = field(default_factory=lambda: _env_int("MAX_UPLOAD_MB", 1024))

    platform: str = field(default_factory=lambda: os.environ.get("PLATFORM", "WGS"))

    #: Scratch space for running jobs. Ephemeral by design.
    work_root: Path = field(
        default_factory=lambda: Path(
            os.environ.get("WORK_ROOT", "/tmp/pharmcare-jobs")
        )
    )

    #: Concurrency. Beagle wants roughly 1-2 GB per job, so this is the knob
    #: that keeps the container inside a free tier's memory limit.
    max_concurrent_jobs: int = field(
        default_factory=lambda: _env_int("MAX_CONCURRENT_JOBS", 2)
    )
    job_ttl_seconds: int = field(
        default_factory=lambda: _env_int("JOB_TTL_SECONDS", 1800)
    )

    #: Analyses one client may start per hour. Each costs ~850 MB and up to
    #: minutes of CPU, so an unthrottled public endpoint lets anyone spend
    #: the whole free tier. 0 disables the limit.
    rate_limit_per_hour: int = field(
        default_factory=lambda: _env_int("RATE_LIMIT_PER_HOUR", 20)
    )
    #: Trust the first X-Forwarded-For hop for the client address. Enable
    #: only behind a proxy that sets it (Cloud Run does); otherwise a client
    #: could forge the header and dodge the limit.
    trust_proxy: bool = field(default_factory=lambda: _env_bool("TRUST_PROXY", False))

    #: Location of the pypgx-bundle reference data.
    bundle: str = field(default_factory=lambda: os.environ.get("PYPGX_BUNDLE", ""))

    @property
    def max_content_length(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def is_production(self) -> bool:
        return self.environment.lower() in {"production", "prod"}

    def validate(self) -> list[str]:
        """Check the configuration. Returns warnings; raises on fatal issues."""
        warnings: list[str] = []

        if self.is_production and self.debug:
            raise ConfigError(
                "FLASK_DEBUG is enabled in production. The Werkzeug debugger "
                "allows arbitrary code execution; refusing to start."
            )

        if self.is_production and not os.environ.get("SECRET_KEY"):
            warnings.append(
                "SECRET_KEY is unset; using a random per-process key. "
                "Sessions will not survive a restart or span replicas."
            )

        if self.platform not in {"WGS", "Targeted"}:
            raise ConfigError(
                f"PLATFORM must be WGS or Targeted, got {self.platform!r}."
            )

        if self.max_concurrent_jobs < 1:
            raise ConfigError("MAX_CONCURRENT_JOBS must be at least 1.")

        if self.max_concurrent_jobs > 4:
            warnings.append(
                f"MAX_CONCURRENT_JOBS={self.max_concurrent_jobs} may exhaust "
                f"memory; phasing needs roughly 1-2 GB per job."
            )

        # The job store is per-process, so multiple gunicorn workers would
        # scatter jobs across processes and status polls would 404 at random.
        workers = os.environ.get("WEB_CONCURRENCY") or os.environ.get("GUNICORN_WORKERS")
        if workers and workers.isdigit() and int(workers) > 1:
            warnings.append(
                f"{workers} gunicorn workers configured, but the job store is "
                f"per-process. Use 1 worker with threads, or job status polls "
                f"will intermittently fail."
            )

        return warnings

    def summary(self) -> dict:
        """Non-secret configuration, for the health endpoint."""
        return {
            "environment": self.environment,
            "platform": self.platform,
            "max_upload_mb": self.max_upload_mb,
            "max_concurrent_jobs": self.max_concurrent_jobs,
        }

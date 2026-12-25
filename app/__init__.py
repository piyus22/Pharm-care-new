"""Application factory."""

from __future__ import annotations

import functools
import gzip
import hashlib
import logging
import os
import shutil
import sys
import time
from pathlib import Path

from flask import Flask, request

from .config import Config
from .jobs import JobStore
from .ratelimit import RateLimiter, UploadGate

__version__ = "2.0.0"


def configure_logging(debug: bool = False) -> None:
    """Configure logging.

    Format deliberately excludes request bodies and filenames; nothing that
    identifies a sample or a person is logged anywhere in this application.
    """
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        stream=sys.stdout,
        force=True,
    )
    # PyPGx and matplotlib are extremely chatty at DEBUG.
    for noisy in ("matplotlib", "PIL", "fuc"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


@functools.lru_cache(maxsize=32)
def _gzipped(path: str, _modified: float) -> bytes:
    return gzip.compress(Path(path).read_bytes(), 6)


#: Pages that read the same for every visitor. A page that mentions someone's
#: genotype is never compressed, so its size cannot leak anything about it.
_FIXED_PAGES = frozenset(
    f"main.{name}"
    for name in ("home", "analyse_form", "about", "medicine_list", "privacy", "terms")
)


def _compress_page(response):
    """Gzip the fixed pages: the tool page drops from 33 KB to about 4 KB."""
    if request.endpoint in _FIXED_PAGES and response.status_code == 200:
        response.vary.add("Accept-Encoding")
        if "gzip" in request.accept_encodings:
            response.set_data(gzip.compress(response.get_data(), 6))
            response.headers["Content-Encoding"] = "gzip"
    return response


def _compress_static(app: Flask, response):
    """Gzip our own scripts and styles: the 3D library drops from 616 KB to 160 KB."""
    if (
        request.endpoint != "static"
        or response.status_code != 200
        or response.mimetype not in {"text/css", "text/javascript", "image/svg+xml"}
    ):
        return response
    response.vary.add("Accept-Encoding")
    if "gzip" in request.accept_encodings and "Range" not in request.headers:
        path = Path(app.static_folder, request.view_args["filename"])
        response.direct_passthrough = False
        response.set_data(_gzipped(str(path), path.stat().st_mtime))
        response.headers["Content-Encoding"] = "gzip"
        if etag := response.get_etag()[0]:
            response.set_etag(etag, weak=True)
    return response


@functools.lru_cache(maxsize=64)
def _fingerprint(path: str, _modified: float) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:10]


def _static_version(app: Flask, endpoint: str, values: dict) -> None:
    """Put a file's own fingerprint in its address, so browsers can keep it.

    Fonts are left alone: style.css names them without one, and two addresses
    for one font would download it twice.
    """
    if endpoint == "static" and not values["filename"].startswith("fonts/"):
        path = Path(app.static_folder, values["filename"])
        if path.is_file():
            values.setdefault("v", _fingerprint(str(path), path.stat().st_mtime))


def _keep_static(response):
    """Fingerprinted files never change, and fonts very rarely do."""
    if request.endpoint == "static" and response.status_code in {200, 304}:
        if "v" in request.args:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        elif request.view_args["filename"].startswith("fonts/"):
            response.headers["Cache-Control"] = "public, max-age=604800"
    return response


def _load_tables() -> None:
    """Read every table before the first visitor, not during their visit.

    Read on demand, the first page took seconds, and visitors who arrived
    together each loaded their own copy: a cache does not hold a lock while
    it fills.
    """
    from .pgx import medicines, reference
    from .pgx.catalog import get_catalog

    get_catalog()
    reference.available_builds()
    medicines.with_use()
    medicines.common()
    medicines.plain_words()


def _sweep(work_root: Path) -> None:
    """Remove uploads that a crash or a power cut left behind.

    Only old ones: a second copy of the app may share the folder.
    """
    for folder in work_root.glob("job-*"):
        try:
            if time.time() - folder.stat().st_mtime > 6 * 3600:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            continue


def create_app(config: Config | None = None) -> Flask:
    config = config or Config()
    configure_logging(config.debug)
    log = logging.getLogger(__name__)

    for warning in config.validate():
        log.warning("%s", warning)

    app = Flask(__name__, template_folder="web/templates", static_folder="web/static")
    app.config.update(
        SECRET_KEY=config.secret_key,
        MAX_CONTENT_LENGTH=config.max_content_length,
        JSON_SORT_KEYS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=config.is_production,
        APP_CONFIG=config,
    )

    # PyPGx resolves its reference data through this environment variable.
    if config.bundle:
        os.environ["PYPGX_BUNDLE"] = config.bundle

    config.work_root.mkdir(parents=True, exist_ok=True)
    _sweep(config.work_root)

    app.extensions["job_store"] = JobStore(
        max_workers=config.max_concurrent_jobs,
        ttl_seconds=config.job_ttl_seconds,
    )

    app.extensions["rate_limiter"] = RateLimiter(config.rate_limit_per_hour)
    app.extensions["upload_gate"] = UploadGate()

    from .web.routes import bp

    app.register_blueprint(bp)
    app.after_request(functools.partial(_compress_static, app))
    app.after_request(_compress_page)
    app.after_request(_keep_static)
    app.url_defaults(functools.partial(_static_version, app))

    @app.context_processor
    def _inject():
        from .pgx.reference import available_builds

        return {
            "app_version": __version__,
            "builds": ", ".join(b.label for b in available_builds()),
        }

    _load_tables()
    log.info("PharmCare v%s ready (%s)", __version__, config.environment)
    return app

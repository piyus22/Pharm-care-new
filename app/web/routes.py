"""HTTP routes.

Privacy design (a hard requirement for this deployment):

* Uploads are streamed into a per-job temporary directory under the
  configured work root and deleted in a ``finally`` block whether the job
  succeeds or fails. Nothing is written to a persistent path.
* Results live in memory only and expire on a TTL.
* No database, no session storage of genomic data, no analytics.
* Sample identifiers, filenames and variant content are never logged.
* Responses carry ``Cache-Control: no-store`` so intermediaries and the
  browser do not retain them.

v1, by contrast, saved every upload into a shared ``uploads/`` directory
keyed by the user-supplied filename (so concurrent users overwrote each
other), and its cleanup ran after the ``except`` block returned, so a failed
request leaked the VCF and the entire PyPGx output tree.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from flask import (
    Blueprint,
    abort,
    current_app,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from werkzeug.exceptions import RequestEntityTooLarge

from ..jobs import Job, JobState
from ..pgx import medicines, pipeline, reference, vcf
from ..pgx.catalog import UnknownDrugError, get_catalog
from ..pgx.service import analyse

log = logging.getLogger(__name__)

bp = Blueprint("main", __name__)

#: Browser features this tool never uses, refused outright.
PERMISSIONS_POLICY = (
    "camera=(), display-capture=(), geolocation=(), microphone=(), payment=(), usb=()"
)


@bp.after_request
def _no_store(response):
    """Prevent caching of anything derived from a user's genome."""
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    # No device capability this tool uses, so the browser is told to deny them
    # all. A hijacked page then cannot reach the camera, microphone or location.
    response.headers["Permissions-Policy"] = PERMISSIONS_POLICY
    # No other site keeps a handle on this window, or embeds what it serves.
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    # Browsers ignore this over plain http, so local use is unaffected.
    if current_app.config["APP_CONFIG"].is_production:
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000"
        )
    # Everything is same-origin: no inline script or style, no third parties.
    # That makes the privacy page's "no outbound requests" a rule the browser
    # enforces, not only something the templates happen to obey.
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; "
        "img-src 'self'; font-src 'self'; connect-src 'self'; worker-src 'self'; "
        "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    )
    return response


def _client_key() -> str:
    """Address used for rate limiting.

    The last hop, which our own proxy wrote. Proxies append, so everything
    before it is whatever the client chose to send.
    """
    config = current_app.config["APP_CONFIG"]
    if config.trust_proxy:
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.rsplit(",", 1)[-1].strip()
    return request.remote_addr or "unknown"


# -- pages ---------------------------------------------------------------


@bp.route("/")
def home():
    return render_template("home.html", active="home", medicines=medicines.with_use())


@bp.route("/analyse")
def analyse_form():
    drugs = get_catalog().drugs()
    common = {m.name for m in medicines.common()}
    return render_template(
        "analyse.html",
        active="analyse",
        drugs=[
            {"name": d.name, "find": medicines.search_text(d.name), "common": d.name in common}
            for d in drugs
        ],
        people=EXAMPLE_PEOPLE,
        build_choices=reference.available_builds(),
        max_upload_mb=current_app.config["APP_CONFIG"].max_upload_mb,
        max_upload=_size(current_app.config["APP_CONFIG"].max_upload_mb),
        max_medicines=MAX_MEDICINES,
    )


@bp.route("/privacy")
def privacy():
    return render_template("privacy.html", active="privacy")


@bp.route("/terms")
def terms():
    return render_template("terms.html", active="terms")


#: Test files a visitor may download or run. A fixed allow-list: a name from
#: the outside is looked up here, never joined onto a path.
EXAMPLE_DIR = Path(__file__).resolve().parents[2] / "data" / "example"
EXAMPLE_FILES = (
    "example.vcf.gz",
    "example-grch37.vcf.gz",
    "example-poor-metaboliser.vcf.gz",
    "example-dpyd.vcf.gz",
    "example-unphased.vcf.gz",
)


#: The examples offered on the tool page, by the name a visitor sees,
#: with the build each one is on and a line about who it is.
EXAMPLE_PEOPLE = (
    ("example.vcf.gz", "Mixed results", "GRCh38", "A bit of everything."),
    (
        "example-poor-metaboliser.vcf.gz",
        "Slow metabolizer",
        "GRCh38",
        "Clears many medicines slowly.",
    ),
    (
        "example-dpyd.vcf.gz",
        "Chemotherapy risk",
        "GRCh38",
        "Sensitive to fluorouracil, a cancer medicine.",
    ),
    (
        "example-grch37.vcf.gz",
        "Older file",
        "GRCh37",
        "The Mixed results person again, on the older genome (hg19).",
    ),
)

#: Most medicines one run answers for: two strips of twelve on the tool page.
#: The cost of a run is bounded by the 16 genes, each read once, not by this.
MAX_MEDICINES = 24


def _size(mb: int) -> str:
    """A limit in the unit a person would use: 64 MB, 1 GB."""
    return f"{mb / 1024:g} GB" if mb >= 1024 else f"{mb} MB"


@bp.route("/examples/<name>")
def example_file(name: str):
    if name not in EXAMPLE_FILES or not (EXAMPLE_DIR / name).is_file():
        abort(404, "That test file does not exist.")
    return send_file(
        EXAMPLE_DIR / name,
        mimetype="application/gzip",
        as_attachment=True,
        download_name=name,
    )


@bp.route("/about")
def about():
    catalog = get_catalog()
    return render_template(
        "about.html",
        active="about",
        drug_count=len(catalog),
        gene_count=len(catalog.genes()),
    )


@bp.route("/medicines")
def medicine_list():
    return render_template("medicines.html", drugs=get_catalog().drugs())


# -- job submission ------------------------------------------------------


@bp.route("/submit", methods=["POST"])
def submit():
    # Everything here runs before the body is read, so a refused upload costs
    # nothing: Flask only starts receiving the file at ``request.form``.
    if request.headers.get("Sec-Fetch-Site", "same-origin") not in {"same-origin", "none"}:
        return _error("Start the check from this site.", 403)
    client = _client_key()
    limiter = current_app.extensions["rate_limiter"]
    if limiter.blocked(client):
        return _too_many(limiter, client)
    with current_app.extensions["upload_gate"].slot(client) as free:
        if not free:
            return _error("Too many uploads at once. Try again shortly.", 503)
        return _accept(client)


def _too_many(limiter, client: str):
    minutes = max(1, limiter.retry_after(client) // 60)
    return _error(
        f"Too many analyses from this address. Try again in about "
        f"{minutes} minute{'s' if minutes != 1 else ''}.",
        429,
    )


def _accept(client: str):
    config = current_app.config["APP_CONFIG"]
    store = current_app.extensions["job_store"]
    catalog = get_catalog()

    names = [n.strip() for n in request.form.getlist("drug") if n.strip()]
    if not names:
        return _error("Choose at least one medicine.", 400)

    drugs: list[str] = []
    for name in names:
        try:
            drugs.append(catalog.get(name).name)
        except UnknownDrugError:
            # v1 rendered a blank results page here.
            return _error(
                f"{name!r} is not in the CPIC recommendation table, so no "
                f"guidance can be produced for it.",
                400,
            )
    drugs = list(dict.fromkeys(drugs))
    if len(drugs) > MAX_MEDICINES:
        return _error(f"Choose up to {MAX_MEDICINES} medicines at a time.", 400)

    example = upload = None
    if request.form.get("source") == "example":
        example = request.form.get("example") or ""
        if example not in EXAMPLE_FILES or not (EXAMPLE_DIR / example).is_file():
            return _error("That example does not exist.", 400)
    else:
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            return _error("Choose a VCF file, or use an example.", 400)
        try:
            vcf.validate_suffix(upload.filename)
        except vcf.VcfError as exc:
            return _error(str(exc), 400)

    # Only a cross-check: the variants decide which build is used (I18).
    chosen_build = request.form.get("build") or ""

    limiter = current_app.extensions["rate_limiter"]
    if not limiter.allow(client):
        return _too_many(limiter, client)

    if store.active_count() >= store.max_workers * 4:
        return _error(
            "The server is busy processing other analyses. Try again shortly.",
            503,
        )

    # The upload MUST be written to disk here, in the request handler, not
    # inside the worker thread. Werkzeug closes the incoming stream when the
    # request context ends, so deferring the save produced "read of closed
    # file" on every submission. Saving synchronously also means a client
    # that disconnects mid-upload fails here, with a clear error, rather
    # than inside a job it can no longer see.
    workdir = pipeline.job_workdir(config.work_root, "upload")
    try:
        # Fixed internal name: the user's filename never reaches the filesystem.
        stored = workdir / "upload.vcf"
        if example:
            shutil.copyfile(EXAMPLE_DIR / example, stored)
        else:
            upload.save(stored)
    except Exception:
        shutil.rmtree(workdir, ignore_errors=True)
        log.exception("Failed to store an upload")
        return _error("The upload could not be read. Please try again.", 400)

    def run(job: Job):
        # Attaching the workdir to the job is what guarantees it is removed
        # in JobStore._run's finally block, whatever happens next.
        job.workdir = workdir
        return analyse(
            catalog=catalog,
            drug_names=drugs,
            upload=stored,
            workdir=workdir,
            platform=config.platform,
            chosen_build=chosen_build,
            progress=lambda message: setattr(job, "step", message),
        )

    try:
        job = store.submit(run)
    except Exception:
        # Never leave an uploaded genome behind if queueing fails.
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    log.info("Accepted analysis of %d medicine(s) (job %s)", len(drugs), job.id[:8])

    # Without JavaScript the form is posted by the browser itself, which needs
    # a page to land on rather than JSON. Not ``.best``: Chrome also accepts
    # "application/signed-exchange;v=b3", which Werkzeug ranks above text/html.
    wants = request.accept_mimetypes.best_match(["application/json", "text/html"])
    if wants == "text/html":
        return redirect(url_for("main.job_result", job_id=job.id), 303)

    return jsonify(
        {
            "job": job.id,
            "status_url": url_for("main.job_status", job_id=job.id),
            "result_url": url_for("main.job_result", job_id=job.id),
        }
    ), 202


@bp.route("/jobs/<job_id>/status")
def job_status(job_id: str):
    job = _get_job(job_id)
    return jsonify(job.as_dict())


@bp.route("/jobs/<job_id>")
def job_result(job_id: str):
    job = _get_job(job_id)

    if job.state is JobState.ERROR:
        return (
            render_template("error.html", message=job.error, job_id=job_id),
            200,
        )

    if job.state is not JobState.DONE:
        return render_template("pending.html", job_id=job_id, step=job.step)

    reports = job.result or []
    if not reports:
        return render_template(
            "error.html",
            message="The analysis completed but produced no results.",
            job_id=job_id,
        )

    return render_template("result.html", reports=reports, plain=medicines.plain_words())


def _get_job(job_id: str) -> Job:
    store = current_app.extensions["job_store"]
    job = store.get(job_id)
    if job is None:
        # Expected once the TTL expires; results are intentionally not durable.
        abort(404, "This analysis has expired. Results are never stored.")
    return job


# -- health / errors -----------------------------------------------------


@bp.route("/healthz")
def healthz():
    config = current_app.config["APP_CONFIG"]
    catalog = get_catalog()
    missing_tools = vcf.check_tools()
    missing_bundle = sorted(
        {
            f"{gene} ({build.name})"
            for build in reference.NATIVE_BUILDS
            for gene in pipeline.check_bundle(catalog.genes(), assembly=build.name)
        }
    )

    ready = not missing_tools and not missing_bundle
    payload = {
        "status": "ok" if ready else "degraded",
        "drugs": len(catalog),
        "genes": len(catalog.genes()),
        "builds": [b.name for b in reference.available_builds()],
        "missing_tools": missing_tools,
        "genes_missing_reference_data": missing_bundle,
        **config.summary(),
    }
    return jsonify(payload), (200 if ready else 503)


def _error(message: str, status: int):
    """Return an error as JSON or HTML depending on what the client asked for."""
    wants_json = request.accept_mimetypes.best == "application/json" or request.is_json
    if wants_json:
        return jsonify({"error": message}), status
    return render_template("error.html", message=message), status


@bp.app_errorhandler(RequestEntityTooLarge)
def _too_large(_exc):
    limit = current_app.config["APP_CONFIG"].max_upload_mb
    return _error(
        f"That file is larger than the {_size(limit)} limit. A whole-genome VCF "
        f"needs to be reduced to the relevant gene regions first. "
        f"tools/slice_vcf.py typically brings it under 1 MB.",
        413,
    )


@bp.app_errorhandler(404)
def _not_found(exc):
    return (
        render_template(
            "error.html",
            title="Not available",
            not_found=True,
            message=str(exc.description),
        ),
        404,
    )


@bp.app_errorhandler(500)
def _server_error(_exc):
    # Never leak a traceback to the user, as v1's {"msg": str(e)} did.
    return (
        render_template(
            "error.html",
            message="Something went wrong on the server. Please try again.",
        ),
        500,
    )

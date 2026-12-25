"""Tests for rate limiting, CSP and the provisional flag."""

from __future__ import annotations

import pytest

from app import create_app
from app.config import Config
from app.pgx import pipeline, vcf
from app.pgx.catalog import get_catalog
from app.pgx.pipeline import GenotypeResult
from app.pgx.service import _build_report
from app.ratelimit import RateLimiter

_BODY = (
    "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\n"
    "22\t42126611\t.\tC\tT\t.\tPASS\t.\tGT\t0/1\n"
)


def _vcf(tmp_path, header_lines):
    path = tmp_path / "x.vcf"
    path.write_text("##fileformat=VCFv4.2\n" + "".join(header_lines) + _BODY)
    return path


# -- provisional results --------------------------------------------------


def _report(drug_name, calls, monkeypatch, sv=("CYP2D6", "CYP2B6")):
    monkeypatch.setattr(pipeline, "has_structural_variants", lambda g: g in sv)
    drug = get_catalog().get(drug_name)
    per_gene = {
        g: [GenotypeResult(gene=g, sample="S1", genotype="*1/*1", phenotype=calls[g])]
        for g in drug.genes
        if calls.get(g)
    }
    return _build_report(drug=drug, sample="S1", per_gene=per_gene, failures={})


def test_sv_gene_result_is_provisional(monkeypatch):
    """Invariant I19: a reassuring CYP2D6 result is never shown as final."""
    report = _report("codeine", {"CYP2D6": "Normal Metabolizer"}, monkeypatch)
    assert report.provisional
    assert report.sv_genes == ["CYP2D6"]


def test_non_sv_gene_result_is_not_provisional(monkeypatch):
    report = _report("clopidogrel", {"CYP2C19": "Normal Metabolizer"}, monkeypatch)
    assert not report.provisional


def test_provisional_warning_sits_in_the_verdict(monkeypatch):
    """The caveat renders inside the verdict block, not in a note below it."""
    report = _report("codeine", {"CYP2D6": "Normal Metabolizer"}, monkeypatch)
    app = create_app(Config(environment="test"))
    with app.test_request_context():
        from flask import render_template

        html = render_template("result.html", reports=[report])
    verdict = html.split('class="verdict"')[1].split("</section>")[0]
    assert "Provisional" in verdict
    assert "CYP2D6" in verdict


# -- rate limiting --------------------------------------------------------


@pytest.fixture()
def no_real_jobs(monkeypatch):
    """Accepted submissions must not start genotyping in the background.

    These tests are about the gate in front of the queue. Left unstubbed,
    each accepted job would run PyPGx on a worker thread that outlives the
    test and logs into a stream pytest has already closed.
    """
    from app.web import routes

    monkeypatch.setattr(routes, "analyse", lambda **kwargs: [])


def test_rate_limiter_blocks_after_limit():
    limiter = RateLimiter(limit=3)
    assert all(limiter.allow("a") for _ in range(3))
    assert not limiter.allow("a")
    assert limiter.allow("b"), "one client's limit must not affect another"
    assert limiter.retry_after("a") > 0


def test_rate_limiter_zero_disables():
    limiter = RateLimiter(limit=0)
    assert all(limiter.allow("a") for _ in range(100))


def test_submit_is_rate_limited(tmp_path, no_real_jobs):
    """Invariant I20: job submission is throttled per client."""
    config = Config(environment="test", work_root=tmp_path / "jobs", rate_limit_per_hour=2)
    client = create_app(config).test_client()

    def post():
        path = tmp_path / "ok.vcf"
        path.write_text("##fileformat=VCFv4.2\n" + _BODY)
        with path.open("rb") as handle:
            return client.post(
                "/submit",
                data={"drug": "codeine", "file": (handle, "ok.vcf")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json"},
            )

    assert post().status_code == 202
    assert post().status_code == 202
    blocked = post()
    assert blocked.status_code == 429
    assert "Too many" in blocked.get_json()["error"]


def test_forwarded_header_ignored_unless_proxy_is_trusted(tmp_path, no_real_jobs):
    """Otherwise a client could forge X-Forwarded-For and dodge the limit."""
    config = Config(environment="test", work_root=tmp_path / "jobs", rate_limit_per_hour=1)
    client = create_app(config).test_client()
    path = tmp_path / "ok.vcf"
    path.write_text("##fileformat=VCFv4.2\n" + _BODY)

    codes = []
    for forged in ("1.1.1.1", "2.2.2.2"):
        with path.open("rb") as handle:
            codes.append(
                client.post(
                    "/submit",
                    data={"drug": "codeine", "file": (handle, "ok.vcf")},
                    content_type="multipart/form-data",
                    headers={"Accept": "application/json", "X-Forwarded-For": forged},
                ).status_code
            )
    assert codes == [202, 429]


# -- content security policy ---------------------------------------------


@pytest.mark.parametrize("path", ["/", "/analyse", "/about", "/privacy"])
def test_csp_forbids_inline_and_third_party(path, tmp_path):
    """Invariant I21: the browser enforces 'no outbound requests'."""
    client = create_app(Config(environment="test", work_root=tmp_path)).test_client()
    response = client.get(path)
    csp = response.headers["Content-Security-Policy"]
    assert "default-src 'none'" in csp
    assert "script-src 'self'" in csp
    assert "unsafe-inline" not in csp
    assert "frame-ancestors 'none'" in csp


def test_no_inline_script_in_any_template():
    """A strict CSP only holds if no template carries inline JavaScript."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "app" / "web" / "templates"
    offenders = []
    for path in root.glob("*.html"):
        body = re.sub(r"\{#.*?#\}", "", path.read_text(), flags=re.S)
        if re.search(r"<script(?![^>]*\bsrc=)[^>]*>", body) or re.search(r"\son\w+\s*=", body):
            offenders.append(path.name)
        if re.search(r"\sstyle\s*=", body):
            offenders.append(f"{path.name} (inline style)")
    assert not offenders, offenders


def test_tool_failures_never_show_raw_stderr():
    """tabix's message once reached the page, server temp path included."""
    import subprocess

    from app.pgx import vcf

    stderr = (
        "[E::hts_idx_push] Unsorted positions on sequence #1: 103468336 followed "
        "by 10689942\ntbx_index_build3 failed: /var/folders/x/T/pharmcare-jobs/"
        "job-upload-abc/input.vcf.gz"
    )

    def fake_run(*_a, **_k):
        raise subprocess.CalledProcessError(1, ["tabix"], stderr=stderr)

    import pytest

    mp = pytest.MonkeyPatch()
    mp.setattr(vcf.subprocess, "run", fake_run)
    try:
        with pytest.raises(vcf.VcfError) as err:
            vcf._run(["tabix", "-p", "vcf", "x.vcf.gz"])
    finally:
        mp.undo()
    message = str(err.value)
    assert "out of order" in message
    assert "/var/folders" not in message and "tabix" not in message


# -- attacks tried on 2026-12-25 (I27) -------------------------------------


def _post(client, data, name="x.vcf", **headers):
    import io

    return client.post(
        "/submit",
        data={"drug": "codeine", "file": (io.BytesIO(data), name)},
        content_type="multipart/form-data",
        headers={"Accept": "application/json", **headers},
    )


def _hostile(tmp_path, body: bytes, name="bomb.vcf.gz"):
    import gzip

    path = tmp_path / name
    path.write_bytes(gzip.compress(b"##fileformat=VCFv4.2\n" + body, 9))
    return path


def test_endless_line_is_refused(tmp_path):
    """3 MB of gzip took the server to 3.5 GB of memory."""
    path = _hostile(tmp_path, b"A" * (vcf.MAX_LINE + (2 << 20)))
    with pytest.raises(vcf.VcfError, match="unpacks"):
        vcf.inspect_vcf(path)


def test_zip_bomb_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(vcf, "RATIO_FROM", 1 << 20)
    path = _hostile(tmp_path, b"##x\n" * (4 << 20))
    with pytest.raises(vcf.VcfError, match="unpacks"):
        vcf.inspect_vcf(path)


def test_too_many_people_is_refused(tmp_path):
    path = tmp_path / "crowd.vcf"
    columns = _BODY.split("\n")[0].split("\t")[:9]
    names = [f"S{i}" for i in range(vcf.MAX_PEOPLE + 1)]
    path.write_text("##fileformat=VCFv4.2\n" + "\t".join(columns + names) + "\n")
    with pytest.raises(vcf.VcfError, match="people"):
        vcf.inspect_vcf(path)


@pytest.mark.parametrize("text", ["\u00b2", "9" * 5000, "-1", "", "1e5"])
def test_odd_position_refuses_the_file(tmp_path, text):
    """Skipping the line could lose the variant that decides a result."""
    from app.pgx import reference

    path = tmp_path / "x.vcf"
    path.write_text("##fileformat=VCFv4.2\n" + _BODY.replace("42126611", text))
    with pytest.raises(vcf.VcfError, match="position"):
        list(reference.records(path))


def test_damaged_gzip_has_a_plain_message(tmp_path):
    path = _hostile(tmp_path, b"##x\n" * 9000)
    path.write_bytes(path.read_bytes()[:-20])
    with pytest.raises(vcf.VcfError, match="damaged"):
        vcf.inspect_vcf(path)


def test_errors_never_name_the_exception():
    told = pipeline._explain(ValueError("/tmp/pharmcare-jobs/job-1/input.vcf.gz"), "TPMT")
    assert "/tmp" not in told


def test_client_cannot_choose_its_address_behind_a_proxy(tmp_path, no_real_jobs):
    config = Config(
        environment="test", work_root=tmp_path / "jobs", rate_limit_per_hour=1, trust_proxy=True
    )
    client = create_app(config).test_client()
    body = ("##fileformat=VCFv4.2\n" + _BODY).encode()
    codes = [
        _post(client, body, **{"X-Forwarded-For": f"{i}.1.1.1, 9.9.9.9"}).status_code
        for i in range(2)
    ]
    assert codes == [202, 429]


def test_other_sites_cannot_start_a_check(tmp_path, no_real_jobs):
    client = create_app(Config(environment="test", work_root=tmp_path / "jobs")).test_client()
    body = ("##fileformat=VCFv4.2\n" + _BODY).encode()
    assert _post(client, body, **{"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert _post(client, body, **{"Sec-Fetch-Site": "same-origin"}).status_code == 202


def test_one_client_cannot_hold_every_thread():
    from app.ratelimit import UploadGate

    gate = UploadGate(total=3, each=2)
    with gate.slot("a") as one, gate.slot("a") as two, gate.slot("a") as three:
        assert (one, two, three) == (True, True, False)
        with gate.slot("b") as other, gate.slot("c") as full:
            assert other and not full
    with gate.slot("a") as again:
        assert again


def test_results_expire_without_a_new_submission():
    import time

    from app.jobs import JobStore

    store = JobStore(max_workers=1, ttl_seconds=0)
    job = store.submit(lambda job: ["a result"])
    end = time.monotonic() + 5
    while job.finished_at is None and time.monotonic() < end:
        time.sleep(0.01)
    time.sleep(0.02)
    assert store.get(job.id) is None
    while store._jobs and time.monotonic() < end:
        time.sleep(0.05)
    assert not store._jobs, "the result must leave memory on its own"


def test_uploads_left_by_a_crash_are_removed(tmp_path):
    import os

    old, new = tmp_path / "job-old", tmp_path / "job-new"
    old.mkdir()
    new.mkdir()
    os.utime(old, (0, 0))
    create_app(Config(environment="test", work_root=tmp_path))
    assert not old.exists() and new.exists()


def test_browser_features_are_refused_on_both_copies(tmp_path):
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "cloudflare"))
    try:
        import build
    finally:
        sys.path.pop(0)
    client = create_app(Config(environment="production", work_root=tmp_path)).test_client()
    sent = client.get("/").headers
    hosted = build.headers("x")
    for name in ("Permissions-Policy", "Strict-Transport-Security", "Cross-Origin-Opener-Policy"):
        assert f"  {name}: {sent[name]}\n" in hosted


def test_half_a_request_does_not_hold_a_thread(tmp_path):
    """Forty stalled connections stopped the whole site."""
    import os
    import socket
    import subprocess
    import sys
    import time

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    start = (
        "import app.worker as w; w.HEAD_SECONDS = 1; "
        "from gunicorn.app.wsgiapp import run; run()"
    )
    options = ["--bind", f"127.0.0.1:{port}", "--threads", "2"]
    options += ["--worker-class", "app.worker.PatientWorker", "app:create_app()"]
    server = subprocess.Popen(
        [sys.executable, "-c", start, *options],
        env={**os.environ, "APP_ENV": "test", "WORK_ROOT": str(tmp_path)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        end = time.monotonic() + 40
        while time.monotonic() < end:
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(0.2)
        stalled = [socket.create_connection(("127.0.0.1", port), 5) for _ in range(4)]
        for s in stalled:
            s.sendall(b"GET / HTTP/1.1\r\nHost: x\r\nX-a: ")
        time.sleep(0.3)
        with socket.create_connection(("127.0.0.1", port), 20) as s:
            s.sendall(b"GET /about HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
            assert s.recv(64).startswith(b"HTTP/1.1 200")
    finally:
        server.terminate()
        server.wait(10)

"""Tests for rate limiting, CSP and the provisional flag."""

from __future__ import annotations

import pytest

from app import create_app
from app.config import Config
from app.pgx import pipeline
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

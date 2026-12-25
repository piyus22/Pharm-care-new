"""Tests for report assembly, privacy guarantees and the HTTP layer."""

from __future__ import annotations

import gzip

import pytest

from app import create_app
from app.config import Config, ConfigError
from app.jobs import JobState, JobStore
from app.pgx import vcf
from app.pgx.catalog import get_catalog
from app.pgx.guidance import Action
from app.pgx.pipeline import GenotypeResult
from app.pgx.service import _build_report


@pytest.fixture(scope="module")
def catalog():
    return get_catalog()


@pytest.fixture()
def client(tmp_path):
    config = Config(environment="test", work_root=tmp_path / "jobs")
    app = create_app(config)
    app.config.update(TESTING=True)
    return app.test_client()


def simulate(catalog, drug_name, calls, failures=None):
    drug = catalog.get(drug_name)
    per_gene = {
        gene: (
            [GenotypeResult(gene=gene, sample="S1", genotype="*1/*1", phenotype=calls[gene])]
            if calls.get(gene)
            else []
        )
        for gene in drug.genes
    }
    return _build_report(
        drug=drug, sample="S1", per_gene=per_gene, failures=failures or {}
    )


# -- the uncalled-gene trap ----------------------------------------------


def test_uncalled_gene_never_produces_a_resolved_answer(catalog):
    """A failed genotype must not be laundered into a reassuring result.

    The CPIC table has amitriptyline rows with Phenotype2 = None whose text
    is "Initiate therapy with recommended starting dose". Matching an
    *uncalled* CYP2D6 against that row would report standard dosing when the
    unmeasured gene could be Ultrarapid or Poor -- for both of which CPIC
    says avoid.
    """
    report = simulate(
        catalog,
        "amitriptyline",
        {"CYP2C19": "Normal Metabolizer"},
        {"CYP2D6": "no coverage"},
    )
    assert report.ambiguous
    assert not report.resolved
    # The most restrictive still-possible outcome is surfaced, not hidden.
    assert report.action is Action.AVOID
    assert len(report.alternatives) > 1
    assert any("CYP2D6" in note for note in report.notes)


def test_both_genes_called_resolves_exactly(catalog):
    report = simulate(
        catalog,
        "amitriptyline",
        {"CYP2C19": "Normal Metabolizer", "CYP2D6": "Ultrarapid Metabolizer"},
    )
    assert report.resolved
    assert report.action is Action.AVOID

    report = simulate(
        catalog,
        "amitriptyline",
        {"CYP2C19": "Normal Metabolizer", "CYP2D6": "Normal Metabolizer"},
    )
    assert report.resolved
    assert report.action is Action.STANDARD


def test_primary_gene_uncalled_gives_no_guidance(catalog):
    report = simulate(catalog, "codeine", {}, {"CYP2D6": "no coverage"})
    assert report.ambiguous
    assert report.recommendation is None
    assert report.notes


def test_single_gene_drug_resolves(catalog):
    report = simulate(catalog, "codeine", {"CYP2D6": "Ultrarapid Metabolizer"})
    assert report.resolved
    assert report.action is Action.AVOID


# -- configuration safety ------------------------------------------------


def test_debug_refused_in_production():
    """v1 shipped app.run(host='0.0.0.0', debug=True) -- remote code execution."""
    with pytest.raises(ConfigError):
        Config(environment="production", debug=True).validate()


def test_secret_key_is_not_hardcoded():
    """v1 committed app.secret_key = 'pimadi' to a public repository."""
    a, b = Config().secret_key, Config().secret_key
    assert a != b
    assert len(a) >= 32


# -- job store / cleanup -------------------------------------------------


def test_workdir_removed_after_success(tmp_path):
    store = JobStore(max_workers=1)
    workdir = tmp_path / "job"
    workdir.mkdir()
    (workdir / "upload.vcf").write_text("sensitive")

    def work(job):
        job.workdir = workdir
        return "ok"

    job = store.submit(work)
    _wait(job)
    assert job.state is JobState.DONE
    assert not workdir.exists()


def test_workdir_removed_after_failure(tmp_path):
    """v1's cleanup sat after the except block returned, so it never ran."""
    store = JobStore(max_workers=1)
    workdir = tmp_path / "job"
    workdir.mkdir()
    (workdir / "upload.vcf").write_text("sensitive")

    def work(job):
        job.workdir = workdir
        raise RuntimeError("boom")

    job = store.submit(work)
    _wait(job)
    assert job.state is JobState.ERROR
    assert "boom" not in job.error, "an unplanned error can hold paths or data"
    assert not workdir.exists()


def test_expired_job_is_gone(tmp_path):
    store = JobStore(max_workers=1, ttl_seconds=0)

    def work(job):
        return "ok"

    job = store.submit(work)
    _wait(job)
    store.submit(work)  # triggers a reap
    assert store.get(job.id) is None


def _wait(job, timeout: float = 5.0):
    import time

    deadline = time.monotonic() + timeout
    while not job.state.is_terminal and time.monotonic() < deadline:
        time.sleep(0.02)
    return job


# -- VCF validation ------------------------------------------------------


def test_suffix_validation():
    assert vcf.validate_suffix("sample.vcf.gz") == ".vcf.gz"
    assert vcf.validate_suffix("SAMPLE.VCF") == ".vcf"
    for bad in ("payload.exe", "notes.txt", "archive.zip"):
        with pytest.raises(vcf.VcfError):
            vcf.validate_suffix(bad)


def test_non_vcf_content_rejected(tmp_path):
    path = tmp_path / "fake.vcf"
    path.write_text("this is not a vcf\n")
    with pytest.raises(vcf.VcfError, match="does not look like a VCF"):
        vcf.inspect_vcf(path)


def test_vcf_without_samples_rejected(tmp_path):
    path = tmp_path / "nosamples.vcf"
    path.write_text(
        "##fileformat=VCFv4.2\n"
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\n"
        "22\t42126611\t.\tC\tT\t.\tPASS\t.\n"
    )
    with pytest.raises(vcf.VcfError, match="no sample genotype columns"):
        vcf.inspect_vcf(path)


def test_valid_vcf_inspected(tmp_path):
    path = tmp_path / "ok.vcf"
    path.write_text(_MINIMAL_VCF)
    samples, variants = vcf.inspect_vcf(path)
    assert samples == 1
    assert variants == 2


def test_gzipped_vcf_inspected(tmp_path):
    path = tmp_path / "ok.vcf.gz"
    with gzip.open(path, "wt") as handle:
        handle.write(_MINIMAL_VCF)
    samples, variants = vcf.inspect_vcf(path)
    assert samples == 1


_MINIMAL_VCF = (
    "##fileformat=VCFv4.2\n"
    "##contig=<ID=22>\n"
    "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tSAMPLE1\n"
    "22\t42126611\t.\tC\tT\t.\tPASS\t.\tGT\t0/1\n"
    "22\t42127941\t.\tG\tA\t.\tPASS\t.\tGT\t1/1\n"
)


# -- HTTP ----------------------------------------------------------------


@pytest.mark.parametrize("path", ["/", "/analyse", "/about", "/privacy"])
def test_pages_render(client, path):
    response = client.get(path)
    assert response.status_code == 200


def test_no_store_headers_everywhere(client):
    """Nothing derived from a genome may be cached."""
    for path in ("/", "/analyse", "/privacy"):
        response = client.get(path)
        assert "no-store" in response.headers["Cache-Control"]
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "no-referrer"


def test_disclaimer_on_every_page(client):
    for path in ("/", "/analyse", "/about", "/privacy"):
        body = client.get(path).get_data(as_text=True)
        assert "Research and educational use only" in body
        assert "not a medical device" in body


def test_old_verdict_language_is_gone(client):
    for path in ("/", "/analyse", "/about"):
        body = client.get(path).get_data(as_text=True)
        assert "Take it!" not in body
        assert "Leave it!" not in body


def test_submit_requires_a_drug(client):
    response = client.post("/submit", data={}, headers={"Accept": "application/json"})
    assert response.status_code == 400


def test_submit_rejects_unknown_drug(client):
    """Paracetamol was a default option in v1 and produced a blank page."""
    response = client.post(
        "/submit",
        data={"drug": "Paracetamol"},
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 400
    assert "CPIC" in response.get_json()["error"]


def test_submit_rejects_bad_file_type(client, tmp_path):
    payload = tmp_path / "payload.exe"
    payload.write_bytes(b"MZ\x00")
    with payload.open("rb") as handle:
        response = client.post(
            "/submit",
            data={"drug": "codeine", "file": (handle, "payload.exe")},
            content_type="multipart/form-data",
            headers={"Accept": "application/json"},
        )
    assert response.status_code == 400


def test_missing_job_reports_expiry_not_a_crash(client):
    response = client.get("/jobs/deadbeef")
    assert response.status_code == 404
    assert "never stored" in response.get_data(as_text=True)


def test_healthz_reports_readiness(client):
    response = client.get("/healthz")
    payload = response.get_json()
    assert payload["drugs"] == 59
    assert payload["genes"] == 16
    # Degraded without the reference bundle, which is the honest answer.
    assert payload["status"] in {"ok", "degraded"}


def test_example_download_is_allow_listed(client):
    """Only the named test files can be downloaded; nothing is path-joined."""
    ok = client.get("/examples/example.vcf.gz")
    assert ok.status_code == 200
    assert ok.data[:2] == b"\x1f\x8b"
    for bad in ("../../app/config.py", "..%2F..%2Fapp%2Fconfig.py", "README.md"):
        assert client.get(f"/examples/{bad}").status_code == 404


def test_terms_page_and_branded_404(client):
    assert "Research and educational use only" in client.get("/terms").get_data(as_text=True)
    missing = client.get("/no-such-page")
    assert missing.status_code == 404
    assert "Not available" in missing.get_data(as_text=True)


def test_fonts_are_same_origin_only(client):
    csp = client.get("/").headers["Content-Security-Policy"]
    assert "font-src 'self'" in csp

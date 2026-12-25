"""Several medicines per run, examples, the genome dropdown and AI wording."""

from __future__ import annotations

import csv
import gzip
import io
import re
import time

import pytest
from flask import render_template

from app import create_app
from app.config import Config
from app.pgx import medicines, reference, service
from app.pgx.catalog import DATA_DIR, get_catalog
from app.pgx.guidance import Action, classify
from app.pgx.pipeline import GenotypeResult, PipelineError
from app.web import routes

VCF = (
    b"##fileformat=VCFv4.2\n"
    b"#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\n"
    b"22\t42126611\t.\tC\tT\t.\tPASS\t.\tGT\t0/1\n"
)
JSON = {"Accept": "application/json"}


@pytest.fixture()
def app(tmp_path):
    return create_app(Config(environment="test", work_root=tmp_path / "jobs"))


@pytest.fixture()
def asked(monkeypatch):
    """Record what each accepted submission would analyse, without PyPGx."""
    calls = []

    def fake(**kwargs):
        calls.append({**kwargs, "bytes": kwargs["upload"].read_bytes()})
        return []

    monkeypatch.setattr(routes, "analyse", fake)
    return calls


def wait_for(calls):
    deadline = time.monotonic() + 5
    while not calls and time.monotonic() < deadline:
        time.sleep(0.02)
    return calls[0]


@pytest.fixture()
def genotyped(monkeypatch, tmp_path):
    """Run the real service with PyPGx and the file handling stubbed out."""
    ran = []
    phenotypes = {"CYP2C19": "Intermediate Metabolizer", "CYP2D6": "Intermediate Metabolizer"}

    def run(*, gene, **_):
        ran.append(gene)
        if gene not in phenotypes:
            raise PipelineError(f"No variants were found in the {gene} region.")
        return [GenotypeResult(gene=gene, sample="S1", genotype="*1/*2", phenotype=phenotypes[gene])]

    class Prepared:
        path = tmp_path / "x"
        sample_count = variant_count = 1

    monkeypatch.setattr(service.pipeline, "run", run)
    monkeypatch.setattr(service.vcf, "inspect_vcf", lambda _: (1, 1))
    monkeypatch.setattr(service.vcf, "prepare", lambda *_: Prepared)
    monkeypatch.setattr(service.reference, "normalise", lambda *_: tmp_path / "x")
    monkeypatch.setattr(
        service.reference,
        "detect",
        lambda _: reference.Detection(
            source=reference.GRCH38, target=reference.GRCH38, matched=9, in_regions=9
        ),
    )

    def go(*names, **kwargs):
        reports = service.analyse(
            catalog=get_catalog(), drug_names=names, upload=tmp_path / "u",
            workdir=tmp_path / "w", **kwargs,
        )
        return reports, ran

    return go


# -- several medicines ---------------------------------------------------


def test_each_gene_is_genotyped_once(genotyped):
    reports, ran = genotyped("clopidogrel", "amitriptyline", "citalopram", "codeine")
    assert [r.drug for r in reports] == ["clopidogrel", "amitriptyline", "citalopram", "codeine"]
    assert sorted(ran) == ["CYP2C19", "CYP2D6"]


def test_one_failed_gene_leaves_its_medicines_unresolved(genotyped):
    """I5 across medicines: a failure must not spread, and must not be hidden."""
    reports, _ = genotyped("clopidogrel", "simvastatin")
    by_drug = {r.drug: r for r in reports}
    assert by_drug["clopidogrel"].resolved
    assert not by_drug["simvastatin"].resolved
    assert by_drug["simvastatin"].action is Action.NONE
    assert not by_drug["simvastatin"].calls[0].called


def test_submit_accepts_several_medicines(app, asked):
    response = app.test_client().post(
        "/submit",
        data={"drug": ["codeine", "clopidogrel", "codeine"], "file": (io.BytesIO(VCF), "a.vcf")},
        headers=JSON,
    )
    assert response.status_code == 202
    assert wait_for(asked)["drug_names"] == ["codeine", "clopidogrel"]


def test_submit_caps_the_number_of_medicines(app, asked):
    names = [d.name for d in get_catalog().drugs()][: routes.MAX_MEDICINES + 1]
    response = app.test_client().post(
        "/submit", data={"drug": names, "file": (io.BytesIO(VCF), "a.vcf")}, headers=JSON
    )
    assert response.status_code == 400
    assert str(routes.MAX_MEDICINES) in response.get_json()["error"]
    assert not asked


# -- examples ------------------------------------------------------------


def test_example_runs_without_an_upload(app, asked):
    name = routes.EXAMPLE_PEOPLE[0][0]
    response = app.test_client().post(
        "/submit", data={"drug": "codeine", "source": "example", "example": name}, headers=JSON
    )
    assert response.status_code == 202
    assert wait_for(asked)["bytes"] == (routes.EXAMPLE_DIR / name).read_bytes()


@pytest.mark.parametrize("name", ["", "../../app/config.py", "README.md"])
def test_example_name_is_allow_listed(app, asked, name):
    response = app.test_client().post(
        "/submit", data={"drug": "codeine", "source": "example", "example": name}, headers=JSON
    )
    assert response.status_code == 400
    assert not asked


def test_form_works_without_javascript(app, asked):
    """A browser posting the form itself lands on a page, not on JSON."""
    response = app.test_client().post(
        "/submit",
        data={"drug": "codeine", "file": (io.BytesIO(VCF), "a.vcf")},
        headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
    )
    assert response.status_code == 303
    assert "/jobs/" in response.headers["Location"]


# -- genome dropdown -----------------------------------------------------


def test_dropdown_never_overrules_the_variants(genotyped):
    """I18: the choice is a cross-check. A disagreement is said out loud."""
    reports, _ = genotyped("clopidogrel", chosen_build="GRCh37")
    assert reports[0].build.startswith("GRCh38")
    assert any("You chose GRCh37" in note for note in reports[0].build_notes)

    for agreeing in ("", "GRCh38", "nonsense"):
        reports, _ = genotyped("clopidogrel", chosen_build=agreeing)
        assert not reports[0].build_notes


# -- everyday facts and AI wording ---------------------------------------


def test_medicine_facts_match_the_catalogue():
    names = {d.name for d in get_catalog().drugs()}
    assert set(medicines._medicines()) == names
    assert "plavix" in medicines.search_text("clopidogrel")


def _cpic_texts():
    with (DATA_DIR / "recommendations.csv").open() as handle:
        return {row["Recommendation"].strip() for row in csv.DictReader(handle)}


def test_ai_wording_never_softens_cpic():
    """I23: AI wording is tied to CPIC's exact text and keeps its warning."""
    texts = _cpic_texts()
    for cpic, plain in medicines.plain_words().items():
        assert cpic in texts, f"explains a sentence CPIC no longer uses: {cpic[:60]}"
        if classify(cpic).action is Action.AVOID:
            assert "avoid" in plain.lower() or "advises against" in plain.lower(), plain


def test_ai_wording_sits_below_cpic_and_is_labelled(app, genotyped):
    reports, _ = genotyped("clopidogrel")
    words = medicines.plain_words()
    text = reports[0].recommendation.text
    with app.test_request_context():
        with_ai = render_template("result.html", reports=reports, plain=words)
        without = render_template("result.html", reports=reports, plain={})
    assert with_ai.index(text) < with_ai.index("by AI") < with_ai.index(words[text])
    assert text in without and "by AI" not in without


def test_row_label_says_provisional(app, genotyped):
    """I19: the closed row already says it, not only the opened one."""
    reports, _ = genotyped("codeine")
    reports[0].sv_genes = ["CYP2D6"]
    with app.test_request_context():
        html = render_template("result.html", reports=reports)
    summary = html.split("<summary>")[1].split("</summary>")[0]
    assert "provisional" in summary.lower()


def test_medicines_to_avoid_show_in_the_row_and_the_verdict(app):
    """I2: tamoxifen's standard dosing never reads as plain reassurance."""
    drug = get_catalog().get("tamoxifen")
    calls = {"CYP2D6": [GenotypeResult("CYP2D6", "S1", "*1/*1", "Normal Metabolizer")]}
    report = service._build_report(drug=drug, sample="S1", per_gene=calls, failures={})
    with app.test_request_context():
        html = render_template("result.html", reports=[report])
    assert "Usual dose, with medicines to avoid" in html.split("</summary>")[0]
    verdict = html.split('class="verdict"')[1].split("</section>")[0]
    assert "CPIC also says: Avoid moderate and strong CYP2D6 inhibitors." in verdict


def test_conclusions_never_say_more_than_cpic():
    """I25: a headline repeats CPIC's own amounts and is never kinder than the label."""
    for text in _cpic_texts():
        g = classify(text)
        said = f"{g.conclusion} {g.condition}"
        for number in re.findall(r"\d+(?:\.\d+)?", said):
            assert re.search(rf"(?<![\d.]){re.escape(number)}(?!\d)", text), (said, text)
        if g.action is Action.AVOID:
            assert g.conclusion.startswith("Avoid"), (said, text)
        elif g.action is Action.ALTERNATIVE:
            assert "another" in said.lower(), (said, text)
        elif g.action is Action.ADJUST:
            assert g.conclusion != "Usual dose", (said, text)
        elif g.action is Action.NONE:
            assert g.conclusion == "No recommendation" and "not mean" in g.condition
        if g.is_usual:
            assert g.action is Action.STANDARD and not g.caution
            assert "monitor closely" not in text and "myopathy" not in text
        for word, up in (("reduc", False), ("increase starting", True)):
            if g.action is Action.ADJUST and text.lower().startswith(word):
                assert ("lower" in said or "half" in said) is not up, (said, text)


def test_an_unsettled_result_is_never_filed_under_the_usual_dose(app):
    """I25: only an exact, unconditional match may join the usual-dose list."""
    drug = get_catalog().get("amitriptyline")
    calls = {"CYP2C19": [GenotypeResult("CYP2C19", "S1", "*1/*1", "Normal Metabolizer")]}
    report = service._build_report(drug=drug, sample="S1", per_gene=calls, failures={})
    assert report.ambiguous and not report.usual
    assert "not conclusive" in report.conclusion.lower()
    with app.test_request_context():
        html = render_template("result.html", reports=[report])
    assert "not conclusive" in html.split("</summary>")[0].lower()


def test_static_files_are_compressed(app):
    client = app.test_client()
    headers = {"Accept-Encoding": "gzip"}
    script = client.get("/static/vendor/three.min.js", headers=headers)
    assert script.headers["Content-Encoding"] == "gzip"
    assert len(script.data) < 200_000


def test_static_addresses_change_with_the_file_so_browsers_can_keep_them(app):
    client = app.test_client()
    page = client.get("/").get_data(as_text=True)
    for name in ("style.css", "app.js", "pack.js", "vendor/three.min.js"):
        address = page.split(f"/static/{name}?v=")[1].split('"')[0]
        got = client.get(f"/static/{name}?v={address}")
        assert "immutable" in got.headers["Cache-Control"]
        assert "immutable" not in client.get(f"/static/{name}").headers.get("Cache-Control", "")
    assert "fonts/GildaDisplay-Regular.woff2?" not in page  # style.css asks for it bare
    assert client.get("/").headers["Cache-Control"].startswith("no-store")


CHROME = (
    "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,"
    "image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"
)


@pytest.mark.parametrize(("accept", "status"), [(CHROME, 303), ("*/*", 202)])
def test_chrome_without_scripts_lands_on_a_page(app, asked, accept, status):
    form = {"source": "example", "example": "example.vcf.gz", "drug": "codeine", "agree": "yes"}
    got = app.test_client().post("/submit", data=form, headers={"Accept": accept})
    assert got.status_code == status


def test_only_pages_without_anyones_genes_are_compressed(app):
    client = app.test_client()
    for path in ("/", "/analyse", "/about", "/medicines", "/privacy", "/terms"):
        got = client.get(path, headers={"Accept-Encoding": "gzip"})
        assert got.headers["Content-Encoding"] == "gzip"
        assert gzip.decompress(got.data) == client.get(path).data
    job = app.extensions["job_store"].submit(lambda job: [])
    for path in (f"/jobs/{job.id}", f"/jobs/{job.id}/status"):
        got = client.get(path, headers={"Accept-Encoding": "gzip"})
        assert "Content-Encoding" not in got.headers


def test_tables_are_loaded_before_the_first_visitor(tmp_path):
    get_catalog.cache_clear()
    app = create_app(Config(environment="test", work_root=tmp_path / "jobs"))
    loaded = get_catalog.cache_info().misses
    assert loaded == 1
    app.test_client().get("/analyse")
    assert get_catalog.cache_info().misses == loaded

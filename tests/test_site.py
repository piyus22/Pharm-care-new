"""The copy Cloudflare hosts: the same analysis, with no server behind it.

    pytest -m browser tests/test_site.py

Builds the site (cloudflare/build.py), serves it by Cloudflare's rules, and
compares whole result pages with the ones the server's code writes. Needs the
reference bundle, and the internet for Pyodide (first run) and CheerpJ.
"""

from __future__ import annotations

import gzip
import importlib.util
import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api", reason="needs requirements-browser.txt")
from app.pgx import medicines, pipeline, service, vcf  # noqa: E402
from app.pgx.catalog import get_catalog  # noqa: E402
from tests.site_server import serve  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "data" / "example"
ENGINE = os.environ.get("PHARMCARE_BROWSER", "chromium")

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(
        bool(pipeline.check_bundle(["CYP2C19"], "GRCh37") or vcf.check_tools())
        or shutil.which("java") is None,
        reason="compares with the real pipeline: needs the bundle, htslib and Java",
    ),
]


@pytest.fixture(scope="module")
def folder(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("site_build", ROOT / "cloudflare" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    out = tmp_path_factory.mktemp("site") / "pharmcare-site"
    return build.build(out, ROOT / "dist" / f"pyodide-{build.PYODIDE}")


@pytest.fixture(scope="module")
def requests():
    return []


@pytest.fixture(scope="module")
def site(folder, requests):
    server = serve(folder, requests)
    yield server.url
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        opened = getattr(p, ENGINE).launch()
        yield opened
        opened.close()


@pytest.fixture(scope="module")
def page(browser, site):
    """One tab for the module: the engine takes seconds to load."""
    tab = browser.new_page()
    tab.set_default_timeout(150_000)
    tab.outside = []
    tab.on(
        "request",
        lambda r: r.url.startswith((site, "data:", "blob:")) or tab.outside.append(r.url),
    )
    tab.route("**/three.min.js*", lambda r: r.abort())
    tab.goto(f"{site}/analyse")
    return tab


def unphased(target: Path, genes: tuple[str, ...]) -> Path:
    """The unphased example, cut to a few small genes so Beagle is quick."""
    from app.pgx import reference

    spans = {
        chrom: [(a, z) for a, z, gene in found if gene in genes]
        for chrom, found in reference.gene_regions("GRCh38").items()
    }
    with gzip.open(EXAMPLES / "example-unphased.vcf.gz", "rt") as source, target.open("w") as out:
        for line in source:
            if line[0] != "#":
                chrom, pos = line.split("\t", 2)[:2]
                near = spans.get(chrom.removeprefix("chr"), ())
                if not any(a <= int(pos) <= z for a, z in near):
                    continue
            out.write(line)
    return target


def from_server(file: Path, drugs: list[str], folder: Path, workdir: Path) -> str:
    """The page the server's own code writes, with the hosted copy's addresses."""
    import jinja2

    (archive,) = folder.glob("engine/*/pharmcare.zip")
    urls = json.loads(zipfile.ZipFile(archive).read("urls.json"))
    reports = service.analyse(
        catalog=get_catalog(), drug_names=drugs, upload=file, workdir=workdir / "job"
    )
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(ROOT / "app" / "web" / "templates"), autoescape=True
    )
    env.globals.update(
        site=True, url_for=lambda e, filename="": urls[f"{e}:{filename}" if filename else e]
    )
    return env.get_template("result.html").render(
        reports=reports, plain=medicines.plain_words()
    )


def in_browser(page, file: Path, drugs: list[str]) -> str:
    """Asks the engine itself, so the answer is the page before it is shown."""
    page.evaluate(
        """() => new Promise((done, fail) => {
          if (window.PCCheck && document.getElementById('test-file')) return done();
          const input = document.createElement('input');
          input.type = 'file'; input.id = 'test-file';
          document.body.append(input);
          const s = document.createElement('script');
          s.src = document.querySelector('[data-engine]').dataset.engine;
          s.onload = done; s.onerror = fail;
          document.head.append(s);
        })"""
    )
    page.set_input_files("#test-file", file)
    return page.evaluate(
        """(drugs) => PCCheck.check(
             { file: document.getElementById('test-file').files[0], drugs, build: '' },
             () => {},
           ).catch((e) => 'error: ' + e.message)""",
        drugs,
    )


@pytest.mark.parametrize("name", ["example", "example-grch37", "example-poor-metaboliser"])
def test_same_page_as_the_server(page, folder, tmp_path, name):
    file = EXAMPLES / f"{name}.vcf.gz"
    drugs = ["clopidogrel", "codeine", "amitriptyline", "azathioprine", "warfarin", "simvastatin"]
    drugs = [d for d in drugs if d in {x.name for x in get_catalog().drugs()}]
    assert in_browser(page, file, drugs) == from_server(file, drugs, folder, tmp_path)
    assert page.outside == [], "a phased file needs nothing from anywhere else"


def test_same_page_when_beagle_runs_in_the_browser(page, folder, tmp_path):
    file = unphased(tmp_path / "unphased.vcf", ("CYP3A5", "TPMT", "NUDT15"))
    drugs = ["tacrolimus", "azathioprine"]
    assert in_browser(page, file, drugs) == from_server(file, drugs, folder, tmp_path)
    assert page.outside and all(
        url.startswith("https://cjrtnc.leaningtech.com/") for url in page.outside
    )


def test_a_gene_read_two_ways_looks_the_same_here(page, folder, tmp_path):
    file = ROOT / "tests" / "data" / "faint-cyp2d6.vcf"
    shown = in_browser(page, file, ["codeine"])
    assert "too faint to trust" in shown
    assert shown == from_server(file, ["codeine"], folder, tmp_path)


def test_java_that_hangs_at_the_end_is_started_again(browser, site, tmp_path):
    """It printed its last step and then never answered: seen in 1 gene of 20."""
    file = unphased(tmp_path / "unphased.vcf", ("CYP3A5",))
    tab = browser.new_page()
    tab.set_default_timeout(100_000)
    workers = []

    def first_hangs(route):
        workers.append(1)
        if len(workers) > 1:
            return route.continue_()
        answer = route.fetch()
        stuck = "onmessage = () => postMessage({ closing: true });"
        return route.fulfill(response=answer, body=stuck)

    tab.context.route("**/beagle.js", first_hangs)
    tab.goto(f"{site}/analyse")
    began = time.monotonic()
    assert "Tacrolimus" in in_browser(tab, file, ["tacrolimus"]).title()
    assert len(workers) >= 2
    assert time.monotonic() - began < 90
    tab.context.close()


def test_nothing_of_the_file_is_left_or_sent(page, requests, tmp_path):
    file = unphased(tmp_path / "unphased.vcf", ("CYP3A5",))
    before = len(page.outside)
    assert "Tacrolimus" in in_browser(page, file, ["tacrolimus"]).title()
    left = page.evaluate("async () => (await indexedDB.databases()).map((d) => d.name)")
    assert not [name for name in left if name.startswith("cjFS_")]
    assert {method for method, _ in requests} == {"GET"}
    assert not [url for _, url in requests if "?" in url and "?v=" not in url]
    assert not [url for url in page.outside[before:] if "?" in url]


def test_a_damaged_file_is_refused(page, tmp_path):
    whole = (EXAMPLES / "example.vcf.gz").read_bytes()
    cut = tmp_path / "cut.vcf.gz"
    cut.write_bytes(whole[: len(whole) // 2])
    assert in_browser(page, cut, ["codeine"]).startswith("error: That file is damaged")
    bad = bytearray(whole)
    bad[len(bad) // 2] ^= 0xFF
    cut.write_bytes(bad)
    assert in_browser(page, cut, ["codeine"]).startswith("error: That file is damaged")


def test_a_hostile_file_cannot_run_script_or_fill_memory(page, tmp_path):
    """I27. The name in a file someone was sent is shown on the page."""
    text = gzip.decompress((EXAMPLES / "example.vcf.gz").read_bytes()).decode()
    head, _, rest = text.partition("#CHROM")
    columns, _, lines = rest.partition("\n")
    name = "<img/src=x/onerror=window.hit=1>"
    file = tmp_path / "hostile.vcf"
    file.write_text(f"{head}#CHROM{columns.rpartition(chr(9))[0]}\t{name}\n{lines}")
    shown = in_browser(page, file, ["clopidogrel"])
    assert "&lt;img" in shown and name not in shown

    bomb = tmp_path / "bomb.vcf.gz"
    bomb.write_bytes(gzip.compress(b"##fileformat=VCFv4.2\n" + b"A" * (64 << 20)))
    assert "unpacks to far more" in in_browser(page, bomb, ["codeine"])


def test_the_tool_from_start_to_finish(browser, site):
    tab = browser.new_page()
    faults = []
    tab.on("pageerror", lambda e: faults.append(str(e)))
    tab.route("**/three.min.js*", lambda r: r.abort())
    tab.goto(f"{site}/analyse")
    tab.get_by_text("Example", exact=True).click()
    tab.locator("#find").fill("Plavix")
    tab.locator("#find").press("Enter")
    tab.get_by_text("I understand").click()
    tab.get_by_role("button", name="Check my medicines").click()
    tab.wait_for_url("**/results", timeout=90_000)
    sync_api.expect(tab.get_by_role("heading", level=1)).to_have_text("Your result")
    sync_api.expect(tab.locator("main")).to_contain_text("Avoid the usual dose")
    sync_api.expect(tab.locator("main")).to_contain_text("never left this device")
    tab.reload()
    sync_api.expect(tab.get_by_role("heading", level=1)).to_have_text("Results are not kept")
    assert not faults
    tab.close()


def test_every_link_and_file_exists(folder):
    for page_file in folder.glob("*.html"):
        for address in re.findall(r'(?:href|src|data-[a-z]+)="(/[^"#?]*)', page_file.read_text()):
            name = address.strip("/")
            options = [name, f"{name}.html"] if name else ["index.html"]
            assert any((folder / o).is_file() for o in options), f"{page_file.name}: {address}"


def test_pages_may_not_reach_other_sites(browser, site):
    tab = browser.new_page()
    for path in ("/", "/analyse", "/privacy", "/nope"):
        rule = tab.goto(site + path).headers["content-security-policy"]
        assert "http" not in rule and "unsafe" not in rule, path
    blocked = tab.evaluate(
        "() => fetch('https://cjrtnc.leaningtech.com/5.0/loader.js').then(() => 0, () => 1)"
    )
    assert blocked
    tab.close()

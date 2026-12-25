"""Runs PharmCare's own analysis inside a browser tab.

The code that reads genes and picks CPIC's sentence is the app's, unchanged:
``app.pgx``, PyPGx and fuc, on Python compiled for browsers (Pyodide). Only
what a browser cannot do is replaced here:

* bgzip and tabix are programs; pysam does the same work as a library.
* Java cannot be started from Python. When PyPGx asks for Beagle, the analysis
  stops with :class:`Need`, the page runs Beagle in a worker, and the analysis
  runs again with the answer at hand. Genes already read are remembered.
* Plotting, statistics and interval packages that PyPGx imports but this app
  never uses are empty stand-ins, which saves a 40 MB download.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
from importlib.machinery import ModuleSpec
from pathlib import Path

HERE = Path("/pharmcare")
BUNDLE = Path("/bundle")
UPLOAD = Path("/work/upload.vcf")


# -- packages PyPGx imports and this app never calls -----------------------


class _StandIn(types.ModuleType):
    __path__: list[str] = []

    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return type(name, (), {})


for _name in (
    "matplotlib",
    "matplotlib.pyplot",
    "matplotlib.patches",
    "matplotlib.gridspec",
    "matplotlib_venn",
    "seaborn",
    "statsmodels",
    "statsmodels.formula",
    "statsmodels.formula.api",
    "pyranges",
):
    _module = _StandIn(_name)
    _module.__spec__ = ModuleSpec(_name, None)
    sys.modules[_name] = _module
    _parent, _, _child = _name.rpartition(".")
    if _parent:
        setattr(sys.modules[_parent], _child, _module)

# The web server half of the app, and Flask with it, stays out of the browser.
_app = types.ModuleType("app")
_app.__path__ = [str(HERE / "app")]
sys.modules["app"] = _app
sys.path.insert(0, str(HERE))
os.environ["PYPGX_BUNDLE"] = str(BUNDLE)

import pysam  # noqa: E402
from fuc import pyvcf  # noqa: E402

from app.pgx import catalog, medicines, pipeline, reference, service, vcf  # noqa: E402

# -- programs ---------------------------------------------------------------


class Need(BaseException):
    """The analysis needs Beagle's answer before it can go on.

    Not an ``Exception``: the pipeline turns those into "this gene failed".
    """


_answers: dict[str, dict] = {}
_waiting: dict = {}


def _beagle(command: list[str]) -> None:
    given = dict(part.split("=", 1) for part in command[4:])
    study = Path(given["gt"]).read_bytes()
    options = [f"{key}={given[key]}" for key in ("chrom", "impute", "em")]
    key = hashlib.sha256(study + given["ref"].encode() + " ".join(options).encode()).hexdigest()
    if key not in _answers:
        _waiting.update(key=key, study=study, panel=given["ref"], options=options)
        raise Need
    answer = _answers[key]
    if not answer["ok"]:
        raise subprocess.CalledProcessError(1, command, stderr=answer["log"].encode())
    Path(given["out"] + ".vcf.gz").write_bytes(answer["file"])


def _run(command, *, stdout=None, stderr=None, check=False, text=False):
    """Stands in for ``subprocess.run`` for the three programs the app uses."""
    program = command[0]
    if program == "java":
        _beagle(command)
    elif program == "bgzip":
        with tempfile.TemporaryDirectory() as folder:
            packed = f"{folder}/packed.gz"
            pysam.tabix_compress(command[-1], packed, force=True)
            with open(packed, "rb") as made:
                shutil.copyfileobj(made, stdout)
    elif program == "tabix" and command[1:3] == ["-p", "vcf"]:
        try:
            pysam.tabix_index(command[-1], preset="vcf", force=True)
        except Exception as exc:
            raise subprocess.CalledProcessError(1, command, stderr=str(exc)) from None
    else:
        raise FileNotFoundError(program)
    return subprocess.CompletedProcess(command, 0)


subprocess.run = _run
vcf.check_tools = lambda: []


# -- reference data ---------------------------------------------------------


@functools.cache
def _panel_sites(build_name: str) -> frozenset[tuple[str, int, str, str]]:
    """The panel's sites, from a small list made at build time.

    The server reads them from the 16 full panels. Here that would download
    30 MB before the first question, which genome this is, could be answered.
    """
    sites = set()
    with gzip.open(HERE / "sites" / f"{build_name}.tsv.gz", "rt") as lines:
        for line in lines:
            chrom, pos, ref, alt = line.rstrip("\n").split("\t")
            sites.add((chrom, int(pos), ref, alt))
    return frozenset(sites)


reference.panel_sites = _panel_sites


class _Panel:
    """What PyPGx asks a panel before it calls Beagle: its sites and samples.

    Reading a whole panel (3,202 people, up to 19,425 sites) into a table took
    most of a minute and a gigabyte here, for these two answers.
    """

    def __init__(self, path: str):
        self._sites: list[str] = []
        with gzip.open(path, "rt") as lines:
            for line in lines:
                if line.startswith("##"):
                    continue
                if line.startswith("#"):
                    self.samples = line.rstrip("\n").split("\t")[9:]
                    continue
                chrom, pos, _id, ref, alts = line.split("\t", 5)[:5]
                self._sites += [f"{chrom}-{pos}-{ref}-{alt}" for alt in alts.split(",")]

    def to_variants(self) -> list[str]:
        return self._sites


_panel = functools.lru_cache(maxsize=1)(_Panel)
_read_table = pyvcf.VcfFrame.from_file.__func__


def _from_file(cls, path, *args, **options):
    if isinstance(path, str) and path.startswith(f"{BUNDLE}/1kgp/"):
        return _panel(path)
    return _read_table(cls, path, *args, **options)


pyvcf.VcfFrame.from_file = classmethod(_from_file)


# -- one check --------------------------------------------------------------

_genes: dict[str, list] = {}
_read_gene = pipeline.run


def _remembered(*, gene: str, **rest):
    if gene not in _genes:
        _genes[gene] = _read_gene(gene=gene, **rest)
    return _genes[gene]


pipeline.run = _remembered

_find_build = reference.detect
_found: list = []


def _detect(path: Path):
    if not _found:
        try:
            _found.append(_find_build(path))
        except reference.BuildError as exc:
            if "scripts/fetch_bundle.sh" not in str(exc):
                raise
            looks_like = str(exc).split(". ")[0]
            raise reference.BuildError(
                f"{looks_like}. Convert it to GRCh38 or GRCh37 first, then try again."
            ) from None
    # A copy, because each pass adds its own notes.
    return dataclasses.replace(_found[0], notes=list(_found[0].notes))


reference.detect = _detect


def regions() -> str:
    """Where the genes are on each build, for the page's file reader."""
    out: dict[str, list[list[int]]] = {}
    for build in reference.NATIVE_BUILDS:
        for chrom, spans in reference.gene_regions(build.name).items():
            for start, end, _gene in spans:
                out.setdefault(chrom, []).append([start, end])
    return json.dumps(out)


def forget() -> None:
    """Drop everything that came from a visitor's file."""
    _answers.clear()
    _waiting.clear()
    _genes.clear()
    _found.clear()
    shutil.rmtree("/work", ignore_errors=True)
    UPLOAD.parent.mkdir(parents=True)


def _words(exc: Exception) -> str:
    """The app's own message, without the server that is not here."""
    return str(exc).replace("this server", "this tool")


def panels(drugs_json: str) -> str:
    """The panels this check needs, once the genome is known."""
    try:
        vcf.inspect_vcf(UPLOAD)
        build = reference.detect(UPLOAD).target.name
    except (vcf.VcfError, reference.BuildError) as exc:
        return json.dumps({"error": _words(exc)})
    table = catalog.get_catalog()
    genes = dict.fromkeys(g for name in json.loads(drugs_json) for g in table.get(name).genes)
    return json.dumps({"panels": [f"{build}/{gene}.vcf.gz" for gene in genes]})


def check(drugs_json: str, chosen_build: str, progress) -> str:
    """One pass. Returns the page, an error, or what Beagle has to be asked."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            reports = service.analyse(
                catalog=catalog.get_catalog(),
                drug_names=json.loads(drugs_json),
                upload=UPLOAD,
                workdir=Path("/work/job"),
                chosen_build=chosen_build,
                progress=progress,
            )
        return json.dumps({"page": page(reports)})
    except Need:
        return json.dumps({"beagle": {k: _waiting[k] for k in ("key", "panel", "options")}})
    except (vcf.VcfError, pipeline.PipelineError) as exc:
        return json.dumps({"error": _words(exc)})
    finally:
        shutil.rmtree("/work/job", ignore_errors=True)


def study():
    """The file Beagle has to phase."""
    return _waiting["study"]


def answer(key: str, ok: bool, file, log: str) -> None:
    _answers[key] = {"ok": ok, "file": bytes(file), "log": log}


# -- the results page -------------------------------------------------------


@functools.cache
def _templates():
    import jinja2

    urls = json.loads((HERE / "urls.json").read_text())
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(HERE / "templates"), autoescape=True
    )

    def url_for(endpoint: str, filename: str = "") -> str:
        return urls[f"{endpoint}:{filename}" if filename else endpoint]

    env.globals.update(url_for=url_for, site=True)
    return env


def page(reports) -> str:
    if not reports:
        return _templates().get_template("error.html").render(
            message="The analysis completed but produced no results."
        )
    return _templates().get_template("result.html").render(
        reports=reports, plain=medicines.plain_words()
    )

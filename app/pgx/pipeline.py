"""PyPGx pipeline wrapper.

The single most damaging bug in v1 lived here. Its request handler did:

    os.chdir(id)
    subprocess.run(shlex.split("unzip results.zip"))
    ...
    os.chdir("../")

``os.chdir`` mutates state for the *whole process*, not the request. Under
gunicorn with more than one thread that is a race: two concurrent jobs read
each other's results. Worse, if anything between the two calls raised -- and
the ``except`` block returned early, so it always could -- the worker was
left in the wrong directory permanently and every later request failed.

v2 never changes directory. Each job gets its own temporary tree, every path
handed to PyPGx is absolute, and results are read straight out of the
archive with PyPGx's own ``Archive`` API instead of shelling out to ``unzip``
and globbing for a ``tmp*`` directory.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import warnings
from dataclasses import dataclass, replace
from pathlib import Path

from . import balance, vcf

log = logging.getLogger(__name__)


class PipelineError(Exception):
    """Raised when genotyping fails. Message is safe to show a user."""

    user_safe = True


class BundleMissingError(PipelineError):
    """The pypgx-bundle reference data is absent or incomplete."""


@dataclass(frozen=True)
class GenotypeResult:
    """What PyPGx determined about one sample for one gene."""

    gene: str
    sample: str
    genotype: str
    phenotype: str
    haplotype1: str = ""
    haplotype2: str = ""
    cnv: str = ""
    #: What the gene reads as without its faint signals, when that is another
    #: phenotype (see :mod:`app.pgx.balance`). Neither can then be relied on.
    otherwise: GenotypeResult | None = None

    @property
    def star_alleles(self) -> str:
        """Display form of the diplotype, e.g. ``*1/*4``."""
        return self.genotype or "/".join(
            part for part in (self.haplotype1, self.haplotype2) if part
        )


def has_structural_variants(gene: str) -> bool:
    """True if star alleles for ``gene`` include structural variants.

    Matters because a VCF carries no read-depth information, so copy-number
    changes cannot be detected from it. PyPGx then assumes no structural
    variant is present. For CYP2D6 that assumption is clinically loaded: a
    whole-gene duplication is the usual cause of an Ultrarapid Metabolizer
    phenotype, and CYP2D6 Ultrarapid is exactly the state CPIC warns about
    for codeine and tramadol. Reporting "Normal Metabolizer" while silently
    unable to see a duplication is a false reassurance, so the caller adds a
    caveat to the report.
    """
    try:
        from pypgx.api import core

        table = core.load_gene_table()
        row = table[table.Gene == gene]
        return bool(row.SV.values[0]) if not row.empty else False
    except Exception:  # pragma: no cover - environment dependent
        return False


def bundle_path() -> Path | None:
    """Resolve the pypgx-bundle location the same way PyPGx does."""
    env = os.environ.get("PYPGX_BUNDLE")
    if env:
        return Path(env)
    default = Path.home() / "pypgx-bundle"
    return default if default.exists() else None


def check_bundle(genes: list[str], assembly: str = "GRCh38") -> list[str]:
    """Return the genes whose reference panel is missing from the bundle.

    The bundle layout is ``{bundle}/1kgp/{assembly}/{gene}.vcf.gz``. Checking
    up front turns a confusing mid-pipeline crash into a clear startup error.
    In the original checkout ``pypgx-bundle/`` was an empty directory, so the
    app could not have run at all.
    """
    root = bundle_path()
    if root is None or not root.exists():
        return list(genes)
    return [
        gene
        for gene in genes
        if not (root / "1kgp" / assembly / f"{gene}.vcf.gz").exists()
    ]


def run(
    *,
    gene: str,
    variants: Path,
    workdir: Path,
    assembly: str = "GRCh38",
    platform: str = "WGS",
) -> list[GenotypeResult]:
    """Genotype ``gene``, a second time without its faint signals if it has any.

    A sample whose two readings give different phenotypes carries the second
    one in ``otherwise``. The caller must not report either as settled.
    """
    options = {"gene": gene, "assembly": assembly, "platform": platform}
    results = _genotype(variants=variants, workdir=workdir, **options)
    second = _without_faint(gene, variants, workdir / "second", assembly)
    if second is None:
        return results
    path, touched = second
    if path is None:
        others = {}  # every variant was faint
    else:
        try:
            again = _genotype(variants=path, workdir=workdir / "second", **options)
        except PipelineError:
            log.warning("Second reading of %s failed", gene)
            again = []
        others = {r.sample: r for r in again}
    out = []
    for result in results:
        if result.sample in touched:
            other = others.get(result.sample) or GenotypeResult(gene, result.sample, "", "")
            if other.phenotype != result.phenotype:
                result = replace(result, otherwise=other)
        out.append(result)
    return out


def _without_faint(gene: str, variants: Path, folder: Path, assembly: str):
    """The gene's variants without faint ones and whose they were, or None."""
    from pypgx.api import core

    folder.mkdir(parents=True, exist_ok=True)
    plain = folder / "clear.vcf"
    region = core.get_region(gene, assembly=assembly)
    spots = balance.deciding(gene, assembly)
    touched = balance.without_faint(variants, region, spots, plain)
    if not touched:
        return None
    if not any(not line.startswith("#") for line in plain.read_text().splitlines()):
        return None, touched
    return vcf.prepare(plain, folder).path, touched


def _genotype(
    *,
    gene: str,
    variants: Path,
    workdir: Path,
    assembly: str,
    platform: str,
) -> list[GenotypeResult]:
    """Genotype ``gene`` from ``variants`` and return one result per sample.

    ``workdir`` belongs solely to this job and is created if absent.
    """
    # Imported lazily so the rest of the application -- and the whole test
    # suite -- runs without PyPGx and its heavy scientific stack installed.
    try:
        from pypgx import sdk
        from pypgx.api import pipeline as pypgx_pipeline
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise PipelineError("PyPGx is not installed.") from exc

    missing = check_bundle([gene], assembly=assembly)
    if missing:
        raise BundleMissingError(
            f"Reference data for {gene} ({assembly}) is missing from the "
            f"pypgx-bundle. Run scripts/fetch_bundle.sh."
        )

    variants = variants.resolve()
    if not variants.exists():
        raise PipelineError("The prepared VCF is missing.")

    # PyPGx calls os.mkdir(output) -- single level, and it fails if the
    # directory already exists. So the parent must exist and the target must
    # not. For a two-gene drug this runs once per gene, hence the per-gene
    # subdirectory.
    workdir.mkdir(parents=True, exist_ok=True)
    output = (workdir / "pypgx-output").resolve()
    if output.exists():
        shutil.rmtree(output)

    log.info("Running PyPGx for %s (%s, %s)", gene, assembly, platform)

    try:
        with warnings.catch_warnings():
            # PyPGx warns liberally; surface them in logs, not to the user.
            warnings.simplefilter("always")
            pypgx_pipeline.run_ngs_pipeline(
                gene,
                str(output),
                variants=str(variants),
                assembly=assembly,
                platform=platform,
                # Plotting costs CPU, memory and several seconds per job and
                # nothing in this application ever reads the images. v1 left
                # both enabled and rendered them on every request.
                do_not_plot_copy_number=True,
                do_not_plot_allele_fraction=True,
            )
    except Exception as exc:
        log.exception("PyPGx pipeline failed for %s", gene)
        raise PipelineError(_explain(exc, gene)) from None

    results_archive = output / "results.zip"
    if not results_archive.exists():
        raise PipelineError(
            f"PyPGx finished but produced no results for {gene}."
        )

    # Read the archive directly. No unzip subprocess, no tmp* globbing.
    try:
        frame = sdk.Archive.from_file(str(results_archive)).data
    except Exception as exc:
        log.exception("Could not read PyPGx results for %s", gene)
        raise PipelineError(f"The result for {gene} could not be read.") from exc

    if frame is None or frame.empty:
        raise PipelineError(
            f"PyPGx returned no genotype for {gene}. The VCF may not cover "
            f"this gene's region."
        )

    def cell(row, column: str) -> str:
        value = getattr(row, column, "")
        if value is None:
            return ""
        text = str(value).strip()
        return "" if text.lower() in {"nan", "none", ""} else text

    results = []
    # strict=True: index and rows come from the same frame, so a length
    # mismatch would mean the archive is malformed. Fail loudly rather than
    # silently truncating someone's results.
    for sample, row in zip(
        frame.index, frame.itertuples(index=False), strict=True
    ):
        results.append(
            GenotypeResult(
                gene=gene,
                sample=str(sample),
                genotype=cell(row, "Genotype"),
                phenotype=cell(row, "Phenotype"),
                haplotype1=cell(row, "Haplotype1"),
                haplotype2=cell(row, "Haplotype2"),
                cnv=cell(row, "CNV"),
            )
        )

    log.info("PyPGx returned %d sample result(s) for %s", len(results), gene)
    return results


def _explain(exc: Exception, gene: str) -> str:
    """Turn a PyPGx traceback into something a user can act on.

    v1 returned ``{"msg": str(e)}`` -- a raw internal exception rendered as
    JSON in place of the results page.
    """
    text = str(exc)
    lowered = text.lower()

    if "beagle" in lowered or "java" in lowered:
        return (
            "Statistical phasing failed. This usually means Java is not "
            "available on the server, or the VCF has too few variants in "
            f"the {gene} region to phase."
        )
    if "not a target gene" in lowered or "nottargetgene" in lowered:
        return f"{gene} is not a gene PyPGx can genotype."
    if "index" in lowered and "tbi" in lowered:
        return "The VCF index could not be read. Try re-uploading the file."
    if "empty" in lowered or "no variants" in lowered:
        return (
            f"No variants were found in the {gene} region. Check that the "
            f"VCF covers this gene and uses the expected genome assembly."
        )
    if "assembly" in lowered or "contig" in lowered or "chromosome" in lowered:
        return (
            "Chromosome naming in the VCF did not match the selected genome "
            "assembly. Check whether your data is GRCh37 or GRCh38."
        )
    # Not the exception itself: it can name server paths. It is in the log.
    return "This gene could not be read from the file. Check that it is a valid VCF."


def job_workdir(root: Path, job_id: str) -> Path:
    """Create and return an isolated directory for one job."""
    root.mkdir(parents=True, exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix=f"job-{job_id}-", dir=str(root)))
    return path

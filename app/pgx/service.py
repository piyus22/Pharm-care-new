"""Orchestration: upload -> genotype -> CPIC lookup -> report.

Ties together :mod:`vcf`, :mod:`pipeline`, :mod:`catalog` and :mod:`guidance`.

Two behaviours here exist specifically because v1 got them wrong:

* Every drug's *full* gene set is genotyped, not just ``Gene1``. For the 17
  two-gene drugs, resolving on one gene alone produces advice that can be
  the opposite of correct.
* Several medicines are answered from one run. Each gene is genotyped once
  however many of the medicines need it, and one gene failing leaves every
  medicine that depends on it unresolved.
* When a phenotype combination cannot be resolved, the report says so and
  shows the range of possibilities. It never falls back to an arbitrary row.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from . import pipeline, reference, vcf
from .catalog import Catalog, Drug, Recommendation
from .guidance import Action, Guidance

log = logging.getLogger(__name__)

ProgressFn = Callable[[str], None]

#: Why a gene read two ways is not answered (see :mod:`app.pgx.balance`).
FAINT_NOTE = (
    "some of its signals in this file are too faint to trust, and they change "
    "the result. Reads from a similar gene can cause this."
)


@dataclass
class GeneCall:
    """What was determined for one gene."""

    gene: str
    phenotype: str = ""
    star_alleles: str = ""
    called: bool = True
    note: str = ""


@dataclass
class Report:
    """The complete result for one drug/sample."""

    drug: str
    gene_label: str
    sample: str
    calls: list[GeneCall] = field(default_factory=list)
    recommendation: Recommendation | None = None
    guidance: Guidance | None = None
    #: True when the phenotype pair could not be resolved exactly.
    ambiguous: bool = False
    #: Possible recommendations when ambiguous.
    alternatives: list[Recommendation] = field(default_factory=list)
    guideline_url: str = ""
    cpic_level: str = ""
    fda_label: str = ""
    notes: list[str] = field(default_factory=list)
    #: Called genes whose copy-number changes a VCF cannot show. When this is
    #: non-empty the result is provisional, and the page says so in the
    #: verdict itself rather than in a note underneath it.
    sv_genes: list[str] = field(default_factory=list)
    #: Which genome build the file was on, and how that was established.
    build: str = ""
    build_notes: list[str] = field(default_factory=list)
    #: Set when the file was converted to GRCh38 from another build.
    converted_from: str = ""
    dropped_variants: int = 0

    @property
    def provisional(self) -> bool:
        """True when something outside the guideline could change the answer.

        Either a gene has copy-number variation a VCF cannot show, or the file
        was converted from another build. A converted result is provisional
        even when no variant was dropped: where two builds disagree about the
        reference base (48 panel sites between GRCh37 and GRCh38), a person
        who is reference on the old build has no record in their VCF but is
        non-reference on the new one. Nothing can convert a record that was
        never written, and no drop count can see it. Validated with a real
        chain: CYP2C19 came back *2/*38 instead of *1/*2.
        """
        return bool(self.sv_genes) or bool(self.converted_from)

    @property
    def action(self) -> Action:
        return self.guidance.action if self.guidance else Action.NONE

    @property
    def usual(self) -> bool:
        """True only for a settled answer of the usual dose, nothing attached."""
        return self.resolved and self.guidance is not None and self.guidance.is_usual

    @property
    def conclusion(self) -> str:
        """The headline of this result (I25). Unsettled answers say so in it."""
        if self.ambiguous:
            settled = self.action is not Action.NONE
            return f"{self.action.label}, not conclusive" if settled else "Not conclusive"
        return self.guidance.conclusion if self.guidance else Action.NONE.label

    @property
    def phenotype_summary(self) -> str:
        return " + ".join(
            f"{c.gene}: {c.phenotype or 'not called'}" for c in self.calls
        )

    @property
    def resolved(self) -> bool:
        return self.recommendation is not None and not self.ambiguous


def analyse(
    *,
    catalog: Catalog,
    drug_names: Sequence[str],
    upload: Path,
    workdir: Path,
    platform: str = "WGS",
    chosen_build: str = "",
    progress: ProgressFn | None = None,
) -> list[Report]:
    """Run the full analysis and return one :class:`Report` per drug and sample.

    The genome build is read from the variants (see :mod:`reference`), never
    assumed from server configuration. Genotyping a file on the wrong build
    returns confident reference calls with no error, which is the most
    dangerous failure this application can produce.

    ``chosen_build`` is what the visitor picked in the genome dropdown. It is a
    cross-check only: a disagreement is reported and the variants still decide.
    """

    def step(message: str) -> None:
        log.info("%s", message)
        if progress:
            progress(message)

    drugs: list[Drug] = [catalog.get(name) for name in dict.fromkeys(drug_names)]
    if not drugs:
        raise ValueError("analyse() needs at least one drug")
    genes = list(dict.fromkeys(gene for drug in drugs for gene in drug.genes))

    step("Checking the file")
    workdir.mkdir(parents=True, exist_ok=True)
    vcf.inspect_vcf(upload)

    step("Identifying the genome build")
    try:
        detection = reference.detect(upload)
    except reference.BuildError as exc:
        raise vcf.VcfError(str(exc)) from None
    log.info("Build: %s -> %s", detection.source.name, detection.target.name)

    chosen = reference.BY_NAME.get(chosen_build)
    if chosen is not None and chosen is not detection.source:
        detection.notes.append(
            f"You chose {chosen.label}, but the variants match "
            f"{detection.source.label}, so {detection.source.label} was used"
        )

    if detection.is_converted:
        step(f"Converting from {detection.source.label} to {detection.target.label}")
    normalised = reference.normalise(upload, detection, workdir / "normalised.vcf")

    step("Indexing the VCF")
    prepared = vcf.prepare(normalised, workdir)
    # Deliberately not logged: filename, sample identifiers, variant content.
    log.info(
        "Prepared VCF: %d sample(s), %d variant(s) scanned",
        prepared.sample_count,
        prepared.variant_count,
    )

    # Genotype every gene the chosen drugs need, each one once.
    per_gene: dict[str, list[pipeline.GenotypeResult]] = {}
    failures: dict[str, str] = {}
    for index, gene in enumerate(genes, start=1):
        step(f"Genotyping {gene} ({index} of {len(genes)})")
        try:
            per_gene[gene] = pipeline.run(
                gene=gene,
                variants=prepared.path,
                workdir=workdir / f"gene-{gene}",
                assembly=detection.target.name,
                platform=platform,
            )
        except pipeline.PipelineError as exc:
            # One gene failing should degrade the report, not destroy it.
            log.warning("Genotyping %s failed: %s", gene, exc)
            failures[gene] = str(exc)
            per_gene[gene] = []

    if all(not results for results in per_gene.values()):
        detail = "; ".join(f"{g}: {m}" for g, m in failures.items())
        raise pipeline.PipelineError(
            detail or "Genotyping produced no results for any required gene."
        )

    step("Matching against CPIC guidelines")
    samples = _sample_order(per_gene)
    reports = [
        _build_report(
            drug=drug,
            sample=sample,
            per_gene=per_gene,
            failures=failures,
        )
        for drug in drugs
        for sample in samples
    ]
    for report in reports:
        report.build = detection.summary
        report.build_notes = list(detection.notes)
        if detection.is_converted:
            report.converted_from = detection.source.label
            report.dropped_variants = detection.dropped
    step("Complete")
    return reports


def _sample_order(per_gene: dict[str, list[pipeline.GenotypeResult]]) -> list[str]:
    """Stable, de-duplicated sample list across all genotyped genes."""
    order: list[str] = []
    for results in per_gene.values():
        for result in results:
            if result.sample not in order:
                order.append(result.sample)
    return order


def _build_report(
    *,
    drug: Drug,
    sample: str,
    per_gene: dict[str, list[pipeline.GenotypeResult]],
    failures: dict[str, str],
) -> Report:
    report = Report(
        drug=drug.name,
        gene_label=drug.gene_label,
        sample=sample,
        guideline_url=drug.guideline_url,
        cpic_level=drug.cpic_level,
        fda_label=drug.fda_label,
    )

    phenotypes: dict[str, str] = {}
    for gene in drug.genes:
        match = next(
            (r for r in per_gene.get(gene, []) if r.sample == sample), None
        )
        if match is None or not match.phenotype:
            report.calls.append(
                GeneCall(
                    gene=gene,
                    called=False,
                    note=failures.get(gene, "No genotype returned for this sample."),
                )
            )
            phenotypes[gene] = ""
        elif match.otherwise is not None:
            report.calls.append(GeneCall(gene=gene, called=False, note=FAINT_NOTE))
            phenotypes[gene] = ""
        else:
            report.calls.append(
                GeneCall(
                    gene=gene,
                    phenotype=match.phenotype,
                    star_alleles=match.star_alleles,
                )
            )
            phenotypes[gene] = match.phenotype

    # Warn where a copy-number change could have been missed. A VCF has no
    # read-depth data, so PyPGx assumes no structural variant. For CYP2D6
    # that is the difference between Normal and Ultrarapid Metabolizer.
    sv_genes = [
        call.gene
        for call in report.calls
        if call.called and pipeline.has_structural_variants(call.gene)
    ]
    report.sv_genes = sv_genes
    if sv_genes:
        report.notes.append(
            f"{', '.join(sv_genes)} can carry whole-gene duplications and "
            f"deletions, which cannot be detected from a VCF alone. This "
            f"result assumes none are present. For {', '.join(sv_genes)} a "
            f"missed duplication is the usual cause of an ultrarapid "
            f"metaboliser phenotype, so an unremarkable result here does not "
            f"fully rule one out."
        )

    p1 = phenotypes.get(drug.gene1, "")
    p2 = phenotypes.get(drug.gene2, "") if drug.gene2 else ""

    # An exact match is only trustworthy when every required gene was
    # actually called.
    #
    # The CPIC table contains rows whose secondary phenotype is literally
    # "None", and that means different things for different drugs. For
    # azathioprine it is a deliberate fallback ("Based on NUDT15 ... TPMT
    # genotype is not available"). For amitriptyline it is the plain
    # single-gene recommendation, "Initiate therapy with recommended
    # starting dose", which tacitly assumes CYP2D6 is normal.
    #
    # Matching an uncalled gene against those rows would turn a *failed*
    # genotype into a reassuring answer: amitriptyline would report standard
    # dosing when the unmeasured CYP2D6 could just as easily be Ultrarapid or
    # Poor, for both of which CPIC says avoid. That is v1's bug by another
    # route, so the gate is on the call succeeding rather than on trying to
    # distinguish the two meanings of "None".
    all_genes_called = all(bool(phenotypes.get(gene)) for gene in drug.genes)
    recommendation = drug.lookup(p1, p2) if all_genes_called else None

    if recommendation is not None:
        report.recommendation = recommendation
        report.guidance = recommendation.guidance
        return report

    # No exact match. Report the uncertainty rather than guessing -- this is
    # precisely where v1 called drop_duplicates(keep='first') and returned an
    # arbitrary row.
    report.ambiguous = True

    if not p1:
        report.notes.append(
            f"{drug.gene1} could not be genotyped from this VCF, so no "
            f"CPIC recommendation can be selected."
        )
        return report

    candidates = drug.candidates_for(p1)
    if not candidates:
        report.notes.append(
            f"CPIC has no recommendation recorded for {drug.gene1} "
            f"{p1}. This is not a statement that the drug is safe."
        )
        return report

    report.alternatives = candidates
    report.guidance = drug.worst_case(p1)

    if drug.needs_two_genes and not p2:
        report.notes.append(
            f"{drug.gene2} could not be genotyped from this VCF. This drug's "
            f"recommendation depends on {drug.gene1} and {drug.gene2} "
            f"together, so the result below shows every possibility that "
            f"remains open, and the most restrictive of them. It is not a "
            f"final answer."
        )
    else:
        report.notes.append(
            f"No CPIC row matches this exact phenotype combination "
            f"({', '.join(filter(None, [p1, p2]))}). The closest matches are "
            f"shown below."
        )

    return report

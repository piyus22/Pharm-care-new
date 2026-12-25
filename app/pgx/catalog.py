"""Drug/gene catalogue and CPIC recommendation lookup.

This module fixes the two correctness bugs at the heart of v1.

**Bug 1 -- the invented verdict.** v1 decided actionability from the
phenotype name alone::

    if phenotype.startswith("Normal Metabolizer") or phenotype.startswith("Rapid Metabolizer"):
        "Take it!"
    else:
        "Leave it!"

That contradicts CPIC's own text in both directions: amitriptyline with a
Normal Metabolizer CYP2D6 phenotype is "Avoid amitriptyline use", and plain
``Normal Function`` (a class the heuristic does not recognise at all) fell
through to "Leave it!". v2 emits no verdict of its own -- see
:mod:`app.pgx.guidance`, which classifies CPIC's sentence rather than the
phenotype.

**Bug 2 -- the missing second gene.** 17 of the 59 drugs are keyed on a pair
of genes (CYP2C19+CYP2D6, NUDT15+TPMT, CACNA1S+RYR1, and two statins). v1
genotyped ``Gene1`` only, filtered the table on that single phenotype -- which
returns several rows carrying contradictory advice -- and resolved the
ambiguity with ``drop_duplicates(keep='first')``. For azathioprine that
returns "start with normal starting dose" even when the patient's TPMT status
calls for an alternative drug entirely.

v2 models a drug as requiring one *or two* genes and matches on the full
phenotype tuple.
"""

from __future__ import annotations

import functools
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .guidance import Action, Guidance, classify

log = logging.getLogger(__name__)

_NULLISH = {"", "none", "nan", "na", "n/a", "-"}

DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def _clean(value: object) -> str:
    """Normalise a raw table cell to a display string, or '' when absent."""
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in _NULLISH else text


def normalise_phenotype(phenotype: object) -> str:
    """Canonical key for comparing phenotype strings across sources.

    PyPGx pipeline output and the CPIC table agree on wording but not always
    on case or internal whitespace. v1 compared with ``==``, so a trivial
    difference produced a silent empty result page.
    """
    text = _clean(phenotype)
    return re.sub(r"\s+", " ", text).casefold() if text else ""


@dataclass(frozen=True)
class Recommendation:
    """One CPIC row: a phenotype combination and its advice."""

    #: Phenotype of the drug's primary gene.
    phenotype1: str
    #: Phenotype of the secondary gene, or '' for single-gene drugs.
    phenotype2: str
    text: str
    guidance: Guidance

    @property
    def key(self) -> tuple[str, str]:
        return (
            normalise_phenotype(self.phenotype1),
            normalise_phenotype(self.phenotype2),
        )

    @property
    def phenotype_label(self) -> str:
        parts = [p for p in (self.phenotype1, self.phenotype2) if p]
        return " + ".join(parts) if parts else "Unspecified"


@dataclass(frozen=True)
class Drug:
    """A drug the application can report on, plus its CPIC context."""

    name: str
    gene1: str
    gene2: str = ""
    guideline_url: str = ""
    cpic_level: str = ""
    pharmgkb_level: str = ""
    fda_label: str = ""
    recommendations: tuple[Recommendation, ...] = field(default_factory=tuple)

    @property
    def genes(self) -> tuple[str, ...]:
        """Every gene that must be genotyped to answer for this drug."""
        return tuple(g for g in (self.gene1, self.gene2) if g)

    @property
    def needs_two_genes(self) -> bool:
        return bool(self.gene2)

    @property
    def gene_label(self) -> str:
        return " + ".join(self.genes)

    @property
    def label(self) -> str:
        return f"{self.name} ({self.gene_label})"

    def lookup(
        self, phenotype1: str, phenotype2: str = ""
    ) -> Recommendation | None:
        """Find the recommendation for an exact phenotype combination.

        Returns ``None`` when no row matches. The caller must treat that as
        "unknown", never as "safe".
        """
        want = (normalise_phenotype(phenotype1), normalise_phenotype(phenotype2))
        for rec in self.recommendations:
            if rec.key == want:
                return rec
        return None

    def candidates_for(self, phenotype1: str) -> list[Recommendation]:
        """All rows matching the primary phenotype, whatever the secondary.

        Used to show a two-gene drug's remaining possibilities honestly when
        the second gene could not be called, instead of silently picking one
        as v1 did.
        """
        want = normalise_phenotype(phenotype1)
        return [r for r in self.recommendations if r.key[0] == want]

    def worst_case(self, phenotype1: str) -> Guidance | None:
        """Most restrictive guidance still possible given only gene 1."""
        rows = self.candidates_for(phenotype1)
        if not rows:
            return None
        return max((r.guidance for r in rows), key=lambda g: g.action.severity)


class UnknownDrugError(KeyError):
    """Raised when a drug is not present in the CPIC recommendation table."""


class Catalog:
    """Drug catalogue built from the CPIC tables that ship with PyPGx.

    Derived from data, never hardcoded. v1 hardcoded 61 ``<option>`` tags,
    two of which (Paracetamol, Acetaminophen) are absent from the CPIC table
    -- and being the first two, the default submission always produced a
    blank page.
    """

    def __init__(self, drugs: dict[str, Drug]):
        self._drugs = drugs

    # -- construction ----------------------------------------------------

    @classmethod
    def load(cls) -> Catalog:
        return cls._from_frames(_load_table("recommendation"), _load_table("cpic"))

    @classmethod
    def _from_frames(cls, recommendations: pd.DataFrame, cpic: pd.DataFrame) -> Catalog:
        meta = _build_meta(cpic)

        # Collect rows per drug, preserving table order.
        per_drug: dict[str, list[dict]] = {}
        for row in recommendations.itertuples(index=False):
            drug = _clean(getattr(row, "Drug", ""))
            gene1 = _clean(getattr(row, "Gene1", "")).upper()
            if not drug or not gene1:
                continue
            per_drug.setdefault(drug.casefold(), []).append(
                {
                    "display": drug,
                    "gene1": gene1,
                    "gene2": _clean(getattr(row, "Gene2", "")).upper(),
                    "phenotype1": _clean(getattr(row, "Phenotype1", "")),
                    "phenotype2": _clean(getattr(row, "Phenotype2", "")),
                    "text": _clean(getattr(row, "Recommendation", "")),
                }
            )

        drugs: dict[str, Drug] = {}
        for key, rows in per_drug.items():
            display = rows[0]["display"]
            gene1s = {r["gene1"] for r in rows}
            gene2s = {r["gene2"] for r in rows if r["gene2"]}

            if len(gene1s) != 1:
                log.warning(
                    "Skipping %r: inconsistent primary gene %s",
                    display,
                    sorted(gene1s),
                )
                continue
            if len(gene2s) > 1:
                log.warning(
                    "Skipping %r: inconsistent secondary gene %s",
                    display,
                    sorted(gene2s),
                )
                continue

            gene1 = gene1s.pop()
            gene2 = gene2s.pop() if gene2s else ""

            seen: set[tuple[str, str]] = set()
            recs: list[Recommendation] = []
            for r in rows:
                rec = Recommendation(
                    phenotype1=r["phenotype1"],
                    phenotype2=r["phenotype2"],
                    text=r["text"],
                    guidance=classify(r["text"]),
                )
                # Collapse only exact repeats of the same phenotype pair.
                if rec.key in seen:
                    continue
                seen.add(rec.key)
                recs.append(rec)

            info = meta.get((gene1, key), {}) or meta.get((gene2, key), {})
            drugs[key] = Drug(
                name=display,
                gene1=gene1,
                gene2=gene2,
                guideline_url=info.get("guideline_url", ""),
                cpic_level=info.get("cpic_level", ""),
                pharmgkb_level=info.get("pharmgkb_level", ""),
                fda_label=info.get("fda_label", ""),
                recommendations=tuple(recs),
            )

        return cls(drugs)

    # -- queries ---------------------------------------------------------

    def __len__(self) -> int:
        return len(self._drugs)

    def __contains__(self, drug: object) -> bool:
        return _clean(drug).casefold() in self._drugs

    def get(self, drug: str) -> Drug:
        """Return the :class:`Drug`, or raise :class:`UnknownDrugError`."""
        try:
            return self._drugs[_clean(drug).casefold()]
        except KeyError:
            raise UnknownDrugError(drug) from None

    def drugs(self) -> list[Drug]:
        return sorted(self._drugs.values(), key=lambda d: d.name.casefold())

    def genes(self) -> list[str]:
        """Every gene needed to serve the catalogue.

        16 of PyPGx's 88, which is what makes a minimal reference bundle --
        and therefore free hosting -- practical.
        """
        return sorted({g for d in self._drugs.values() for g in d.genes})

    def two_gene_drugs(self) -> list[Drug]:
        return [d for d in self.drugs() if d.needs_two_genes]


def _build_meta(cpic: pd.DataFrame) -> dict[tuple[str, str], dict[str, str]]:
    """Index CPIC guideline metadata by (gene, drug)."""
    meta: dict[tuple[str, str], dict[str, str]] = {}
    if cpic is None or cpic.empty:
        return meta
    for row in cpic.itertuples(index=False):
        key = (
            _clean(getattr(row, "Gene", "")).upper(),
            _clean(getattr(row, "Drug", "")).casefold(),
        )
        meta[key] = {
            "guideline_url": _clean(getattr(row, "Guideline", "")),
            "cpic_level": _clean(getattr(row, "CPICLevel", "")),
            "pharmgkb_level": _clean(getattr(row, "PharmGKBLevel", "")),
            "fda_label": _clean(getattr(row, "FDALabel", "")),
        }
    return meta


def _load_table(which: str) -> pd.DataFrame:
    """Load a CPIC table from PyPGx, falling back to the vendored snapshot."""
    func_name, filename = {
        "recommendation": ("load_recommendation_table", "recommendations.csv"),
        "cpic": ("load_cpic_table", "cpic.csv"),
    }[which]

    try:
        import pypgx

        frame = getattr(pypgx, func_name)()
        log.debug("Loaded %s table from PyPGx (%d rows)", which, len(frame))
        return frame
    except Exception as exc:  # pragma: no cover - environment dependent
        log.info("Using vendored %s snapshot (PyPGx unavailable: %s)", which, exc)

    path = DATA_DIR / filename
    if not path.exists():
        raise FileNotFoundError(
            f"Neither PyPGx nor the vendored snapshot at {path} is available."
        )
    return pd.read_csv(path)


@functools.lru_cache(maxsize=1)
def get_catalog() -> Catalog:
    """Process-wide cached catalogue.

    The tables are immutable at runtime, so they are parsed once. v1 called
    ``pypgx.load_recommendation_table()`` on every request.
    """
    catalog = Catalog.load()
    log.info(
        "Catalogue ready: %d drugs, %d genes, %d requiring two genes",
        len(catalog),
        len(catalog.genes()),
        len(catalog.two_gene_drugs()),
    )
    return catalog


__all__ = [
    "Action",
    "Catalog",
    "Drug",
    "Recommendation",
    "UnknownDrugError",
    "get_catalog",
    "normalise_phenotype",
]

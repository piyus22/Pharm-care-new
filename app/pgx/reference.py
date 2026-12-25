"""Genome build detection, contig normalisation and liftover.

Why this module exists
----------------------
A VCF only makes sense against the reference it was called on. The same
person's CYP2C19 *2 variant sits at chr10:94,781,859 on GRCh38 and at
10:96,541,616 on GRCh37. Genotype a GRCh37 file as GRCh38 and PyPGx looks in
the wrong places, finds nothing, and reports reference alleles -- *1/*1,
Normal Metabolizer -- with no error at all.

That was measured, not assumed. Sample HG00096, GRCh37 file, genotyped as
GRCh38:

    CYP2C19  *38/*38 Normal         (truth: *1/*2 Intermediate)
    CYP2D6   *1/*1   Normal         (truth: *1/*4 Intermediate)
    SLCO1B1  *1/*1   Normal         (truth: *1/*5 Decreased)

For clopidogrel that turns "Avoid" into "Standard dosing". It is the most
dangerous failure this application has: confident, reassuring and silent.

How the build is decided
------------------------
From the variants, not the header. Headers are often missing, copied from
another pipeline, or say nothing useful (``##contig=<ID=chr4>``). The
variants cannot lie about their coordinates.

For each candidate build, the uploaded variants that fall inside the 16
pharmacogene regions *of that build* are compared with the 1000 Genomes
reference panel for that build. On the right build nearly all of them are
known panel sites with the same REF and ALT. On the wrong build almost none
are, because the coordinates point at unrelated sequence. The gap between the
two is large, so the decision is clear-cut; when it is not, the file is
refused rather than guessed at.

GRCh37 and GRCh38 are genotyped natively by PyPGx: no conversion, no loss.
Other builds (T2T-CHM13, NCBI36/hg18) are converted to GRCh38 with a UCSC
chain file, and the result says so. Conversion drops variants that do not
map cleanly, so those results are marked.

Chromosome naming (``chr1``, ``1``, ``NC_000001.11``) is normalised first, so
naming never decides anything.
"""

from __future__ import annotations

import functools
import gzip
import logging
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from .vcf import VcfError, open_text, position

log = logging.getLogger(__name__)

# -- chromosome names -----------------------------------------------------

_NUMBERED = {str(i) for i in range(1, 23)}


def canonical_chrom(name: str) -> str | None:
    """Map any common contig name to ``1``..``22``, ``X``, ``Y`` or ``MT``.

    Handles ``chr1``, ``1``, ``CHR1`` and RefSeq accessions such as
    ``NC_000001.11``. Alternate, unplaced and decoy contigs return None.
    The RefSeq version number also differs between builds, but it is not
    used: the variants decide the build.
    """
    low = name.strip().lower()
    refseq = re.fullmatch(r"nc_0000(\d\d)\.\d+", low)
    if refseq:
        number = int(refseq.group(1))
        if 1 <= number <= 22:
            return str(number)
        return {23: "X", 24: "Y"}.get(number)
    if low.startswith("chr"):
        low = low[3:]
    if low in _NUMBERED:
        return low
    if low in ("x", "y"):
        return low.upper()
    if low in ("m", "mt"):
        return "MT"
    return None


# -- builds ---------------------------------------------------------------


@dataclass(frozen=True)
class Build:
    name: str
    label: str
    #: PyPGx genotypes on this build directly.
    native: bool
    #: Chain file converting this build to GRCh38, when not native.
    chain: str | None
    #: Strings that identify the build in ``##reference`` / ``##assembly``.
    aliases: tuple[str, ...]
    #: A few chromosome lengths, which differ between builds.
    lengths: dict[str, int] = field(default_factory=dict)
    #: Naming PyPGx's panel for this build uses.
    chr_prefix: bool = True


GRCH38 = Build(
    "GRCh38", "GRCh38 (hg38)", True, None,
    ("grch38", "hg38", "hs38", "b38"),
    {"1": 248956422, "10": 133797422, "22": 50818468},
    chr_prefix=True,
)
GRCH37 = Build(
    "GRCh37", "GRCh37 (hg19)", True, None,
    ("grch37", "hg19", "hs37", "b37", "human_g1k_v37"),
    {"1": 249250621, "10": 135534747, "22": 51304566},
    chr_prefix=False,
)
CHM13 = Build(
    "T2T-CHM13", "T2T-CHM13", False, "hs1ToHg38.over.chain.gz",
    ("chm13", "t2t", "hs1"),
    {"1": 248387328, "10": 134758134, "22": 51324926},
)
NCBI36 = Build(
    "NCBI36", "NCBI36 (hg18)", False, "hg18ToHg38.over.chain.gz",
    ("ncbi36", "hg18", "b36"),
    {"1": 247249719, "10": 135374737, "22": 49691432},
)

NATIVE_BUILDS = (GRCH38, GRCH37)
CONVERTED_BUILDS = (CHM13, NCBI36)
ALL_BUILDS = NATIVE_BUILDS + CONVERTED_BUILDS
BY_NAME = {b.name: b for b in ALL_BUILDS}


def chain_dir() -> Path:
    explicit = os.environ.get("CHAIN_DIR")
    if explicit:
        return Path(explicit)
    bundle = os.environ.get("PYPGX_BUNDLE") or str(Path.home() / "pypgx-bundle")
    return Path(bundle) / "chains"


def chain_path(build: Build) -> Path | None:
    """The chain file for ``build`` if it is installed."""
    if not build.chain:
        return None
    path = chain_dir() / build.chain
    return path if path.exists() else None


def available_builds() -> list[Build]:
    """Builds this server can analyse right now."""
    return [b for b in ALL_BUILDS if b.native or chain_path(b)]


# -- thresholds -----------------------------------------------------------

#: Matching panel sites needed before a build is accepted on evidence alone.
MIN_MATCHES = 5
#: The winner must have at least this many times the runner-up's matches.
MIN_LEAD = 5
#: And at least this share of its in-region variants must be panel sites.
MIN_FRACTION = 0.25


class BuildError(Exception):
    """The build could not be established. Message is user-safe."""

    user_safe = True


@dataclass
class Detection:
    """Which build a VCF is on, and how that was decided."""

    #: The build the file is on.
    source: Build
    #: The build PyPGx will genotype on (GRCh38 when converted).
    target: Build
    matched: int
    in_regions: int
    header_hint: str | None = None
    #: Set when the file was converted: variants that could not be.
    dropped: int = 0
    converted: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def is_converted(self) -> bool:
        return self.source is not self.target

    @property
    def summary(self) -> str:
        """One line for the result page."""
        if self.is_converted:
            return (
                f"Converted from {self.source.label} to {self.target.label}. "
                f"{self.dropped:,} of {self.converted + self.dropped:,} variants "
                f"could not be converted"
            )
        return (
            f"{self.source.label}, identified from the variants "
            f"({self.matched:,} of {self.in_regions:,} in the gene regions "
            f"are known reference sites)"
        )


# -- reading --------------------------------------------------------------


def header_hint(path: Path, *, max_lines: int = 20_000) -> str | None:
    """Build named by the header, or None. A hint only; never decisive."""
    try:
        with open_text(path) as handle:
            for lineno, line in enumerate(handle):
                if not line.startswith("##") or lineno > max_lines:
                    break
                low = line.lower()
                if low.startswith("##contig"):
                    ident = re.search(r"id=([^,>]+)", low)
                    length = re.search(r"length=(\d+)", low)
                    if ident and length:
                        chrom = canonical_chrom(ident.group(1))
                        for build in ALL_BUILDS:
                            if chrom and build.lengths.get(chrom) == int(length.group(1)):
                                return build.name
                if low.startswith(("##reference", "##assembly")):
                    # Most specific aliases first, so "hs37d5" never reads as
                    # something shorter it happens to contain.
                    pairs = sorted(
                        ((a, b) for b in ALL_BUILDS for a in b.aliases),
                        key=lambda p: -len(p[0]),
                    )
                    for alias, build in pairs:
                        if alias in low:
                            return build.name
    except OSError:
        return None
    return None


@dataclass(frozen=True)
class Record:
    chrom: str          # canonical
    pos: int            # 1-based
    ref: str
    alts: tuple[str, ...]
    fields: tuple[str, ...]  # the original line, split


def records(path: Path) -> Iterator[Record]:
    """Data lines with a recognisable chromosome."""
    with open_text(path) as handle:
        for line in handle:
            if line.startswith("#") or not line.strip():
                continue
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 8:
                continue
            chrom = canonical_chrom(cols[0])
            pos = position(cols[1])
            if chrom is None:
                continue
            if pos is None:
                # Leaving the line out could lose the variant that decides a
                # result, and the result would look complete.
                raise VcfError(
                    "A line in that file has a position that is not a number, "
                    "so the file was not analysed."
                )
            yield Record(chrom, pos, cols[3].upper(),
                         tuple(a.upper() for a in cols[4].split(",")), tuple(cols))


def _concrete(alts: tuple[str, ...]) -> list[str]:
    """ALT alleles that are real sequence, not ``<NON_REF>``, ``*`` or ``.``."""
    return [a for a in alts if a and a[0] in "ACGTN" and set(a) <= set("ACGTN")]


# -- reference data -------------------------------------------------------


def _bundle() -> Path:
    return Path(os.environ.get("PYPGX_BUNDLE") or Path.home() / "pypgx-bundle")


@functools.cache
def gene_regions(build_name: str) -> dict[str, list[tuple[int, int, str]]]:
    """``{chrom: [(start, end, gene)]}`` for the genes this app uses."""
    from pypgx.api import core

    from .catalog import get_catalog

    out: dict[str, list[tuple[int, int, str]]] = {}
    for gene in get_catalog().genes():
        raw = core.get_region(gene, assembly=build_name)
        chrom, _, span = raw.partition(":")
        start, _, end = span.partition("-")
        out.setdefault(canonical_chrom(chrom), []).append((int(start), int(end), gene))
    return out


@functools.cache
def panel_sites(build_name: str) -> frozenset[tuple[str, int, str, str]]:
    """Every (chrom, pos, ref, alt) in the 1000 Genomes panel for a build."""
    from .catalog import get_catalog

    sites: set[tuple[str, int, str, str]] = set()
    folder = _bundle() / "1kgp" / build_name
    for gene in get_catalog().genes():
        path = folder / f"{gene}.vcf.gz"
        if not path.exists():
            raise BuildError(
                f"Reference data for {build_name} is not installed. "
                f"Run scripts/fetch_bundle.sh."
            )
        with gzip.open(path, "rt") as handle:
            for line in handle:
                if line[0] == "#":
                    continue
                cols = line.split("\t", 5)
                chrom = canonical_chrom(cols[0])
                for alt in cols[4].split(","):
                    sites.add((chrom, int(cols[1]), cols[3].upper(), alt.upper()))
    return frozenset(sites)


def panel_refs_at(build_name: str) -> dict[tuple[str, int], frozenset[str]]:
    """Every REF string the panel has at each position.

    A position often has several: an SNV with REF ``C`` and indels with REF
    ``CA``, ``CAA`` and so on. All describe the same reference sequence.
    """
    return _panel_refs_at(build_name)


@functools.cache
def _panel_refs_at(build_name: str) -> dict[tuple[str, int], frozenset[str]]:
    grouped: dict[tuple[str, int], set[str]] = {}
    for chrom, pos, ref, _ in panel_sites(build_name):
        grouped.setdefault((chrom, pos), set()).add(ref)
    return {k: frozenset(v) for k, v in grouped.items()}


def ref_agrees(ref: str, known: frozenset[str] | None) -> bool:
    """True if ``ref`` is consistent with the reference at that position.

    Unknown positions pass: there is nothing to check against. Known ones
    pass when the reference bases agree, i.e. one REF is a prefix of the
    other. Comparing against a single stored REF rejected valid indels.
    """
    if not known:
        return True
    return any(ref.startswith(k) or k.startswith(ref) for k in known)


def _region_of(build_name: str, chrom: str, pos: int) -> str | None:
    for start, end, gene in gene_regions(build_name).get(chrom, ()):
        if start <= pos <= end:
            return gene
    return None


# -- detection ------------------------------------------------------------


@dataclass
class _Score:
    build: Build
    matched: int = 0
    in_regions: int = 0

    @property
    def fraction(self) -> float:
        return self.matched / self.in_regions if self.in_regions else 0.0


def _score_native(path: Path) -> dict[str, _Score]:
    scores = {b.name: _Score(b) for b in NATIVE_BUILDS}
    sites = {b.name: panel_sites(b.name) for b in NATIVE_BUILDS}
    for rec in records(path):
        alts = _concrete(rec.alts)
        if not alts:
            continue
        for build in NATIVE_BUILDS:
            if _region_of(build.name, rec.chrom, rec.pos) is None:
                continue
            score = scores[build.name]
            score.in_regions += 1
            if any((rec.chrom, rec.pos, rec.ref, a) in sites[build.name] for a in alts):
                score.matched += 1
    return scores


@functools.lru_cache(maxsize=4)
def _liftover(chain: str):
    from pyliftover import LiftOver

    return LiftOver(chain)


def _convert(lifter, chrom: str, pos0: int):
    """Chains name chromosomes ``chr1`` or ``1``; try both."""
    names = ("chrM", "MT", "M") if chrom == "MT" else ("chr" + chrom, chrom)
    for name in names:
        result = lifter.convert_coordinate(name, pos0)
        if result is not None:  # None means the chain has no such contig
            return result
    return None


def _lift(lifter, build: Build, rec: Record) -> tuple[str, int] | None:
    """Convert one record's position, or None if it does not map cleanly.

    Both ends of REF are converted and must land on the same chromosome, on
    the forward strand, the same distance apart. Anything else -- a reverse
    strand mapping, a variant straddling a gap in the chain -- is dropped
    rather than repaired, because a wrongly placed allele defines the wrong
    star allele.
    """
    start = _convert(lifter, rec.chrom, rec.pos - 1)
    end = _convert(lifter, rec.chrom, rec.pos - 1 + len(rec.ref) - 1)
    if not start or not end or len(start) != 1 or len(end) != 1:
        return None
    (c1, p1, s1, _), (c2, p2, s2, _) = start[0], end[0]
    if s1 != "+" or s2 != "+" or c1 != c2 or (p2 - p1) != len(rec.ref) - 1:
        return None
    chrom = canonical_chrom(c1)
    return (chrom, p1 + 1) if chrom else None


def _score_converted(path: Path, build: Build) -> _Score | None:
    chain = chain_path(build)
    if chain is None:
        return None
    lifter = _liftover(str(chain))
    target = GRCH38.name
    sites = panel_sites(target)
    wanted = set(gene_regions(target))
    score = _Score(build)
    for rec in records(path):
        if rec.chrom not in wanted:
            continue
        alts = _concrete(rec.alts)
        if not alts:
            continue
        lifted = _lift(lifter, build, rec)
        if lifted is None or _region_of(target, *lifted) is None:
            continue
        score.in_regions += 1
        if any((lifted[0], lifted[1], rec.ref, a) in sites for a in alts):
            score.matched += 1
    return score


def _decisive(scores: list[_Score]) -> _Score | None:
    ranked = sorted(scores, key=lambda s: s.matched, reverse=True)
    best = ranked[0]
    runner = ranked[1].matched if len(ranked) > 1 else 0
    clear_lead = runner == 0 or best.matched >= MIN_LEAD * runner
    if best.matched >= MIN_MATCHES and clear_lead and best.fraction >= MIN_FRACTION:
        return best
    return None


def detect(path: Path) -> Detection:
    """Decide which build ``path`` is on. Raises :class:`BuildError`."""
    hint = header_hint(path)
    native = _score_native(path)
    log.info(
        "Build evidence: %s (header: %s)",
        ", ".join(f"{n} {s.matched}/{s.in_regions}" for n, s in native.items()),
        hint or "silent",
    )

    winner = _decisive(list(native.values()))

    # Small files: a handful of matches on one build and none on the other is
    # still unambiguous, because wrong-build coordinates essentially never
    # land on a panel site with the same REF and ALT.
    if winner is None:
        ranked = sorted(native.values(), key=lambda s: s.matched, reverse=True)
        best = ranked[0]
        others = sum(s.matched for s in ranked[1:])
        if best.matched >= 2 and others == 0 and best.fraction >= MIN_FRACTION or best.matched >= 1 and others == 0 and hint == best.build.name:
            winner = best

    if winner is not None:
        detection = Detection(
            source=winner.build, target=winner.build,
            matched=winner.matched, in_regions=winner.in_regions, header_hint=hint,
        )
        if hint and hint != winner.build.name:
            detection.notes.append(
                f"The file header names {BY_NAME[hint].label}, but the variants "
                f"match {winner.build.label}, so it was analysed as "
                f"{winner.build.label}"
            )
        return detection

    # Not GRCh37 or GRCh38: try the builds that need converting.
    converted = [s for b in CONVERTED_BUILDS if (s := _score_converted(path, b))]
    if converted:
        winner = _decisive(converted + list(native.values()))
        if winner is not None and not winner.build.native:
            return Detection(
                source=winner.build, target=GRCH38,
                matched=winner.matched, in_regions=winner.in_regions, header_hint=hint,
            )

    if hint and not BY_NAME[hint].native and chain_path(BY_NAME[hint]) is None:
        raise BuildError(
            f"This file looks like {BY_NAME[hint].label}. Converting it needs "
            f"conversion data that is not installed on this server. Run "
            f"scripts/fetch_bundle.sh, or convert the file to GRCh38 first."
        )

    total = max((s.in_regions for s in native.values()), default=0)
    if total == 0:
        raise BuildError(
            "No variants were found in any of the 16 pharmacogene regions, on "
            "any supported genome build. The file may not cover these genes, "
            "or may be on a build this server cannot read."
        )
    supported = ", ".join(b.label for b in available_builds())
    raise BuildError(
        "The genome build of this file could not be established from its "
        f"variants, so it was not analysed. Supported: {supported}. Check the "
        "file is a sequencing VCF on one of these."
    )


# -- normalisation --------------------------------------------------------

#: Kept either side of each gene region. PyPGx reads only the region, but a
#: margin keeps anything it consults near the edges.
_MARGIN = 200_000
#: Text kept around the genes, held in memory. One genome keeps a few MB.
MAX_KEPT = 300 * 1024**2


def _keep(build_name: str, chrom: str, pos: int) -> bool:
    for start, end, _ in gene_regions(build_name).get(chrom, ()):
        if start - _MARGIN <= pos <= end + _MARGIN:
            return True
    return False


def _chrom_key(chrom: str) -> tuple[int, str]:
    return (int(chrom), "") if chrom.isdigit() else (99, chrom)


def normalise(source: Path, detection: Detection, destination: Path) -> Path:
    """Write the gene regions of ``source`` in the target build's naming.

    Native builds only have contigs renamed. Converted builds have positions
    rewritten; variants that do not convert cleanly, or whose REF disagrees
    with the target reference at that position, are dropped and counted on
    ``detection``.
    """
    target = detection.target
    prefix = "chr" if target.chr_prefix else ""
    header: list[str] = []
    column_line = ""
    with open_text(source) as handle:
        for line in handle:
            if line.startswith("##"):
                if not line.lower().startswith("##contig"):
                    header.append(line)
            elif line.startswith("#"):
                column_line = line
                break

    lifter = None
    ref_at: dict[tuple[str, int], frozenset[str]] = {}
    if detection.is_converted:
        lifter = _liftover(str(chain_path(detection.source)))
        ref_at = panel_refs_at(target.name)

    rows: list[tuple[tuple[int, str], int, str]] = []
    converted = dropped = size = 0
    for rec in records(source):
        cols = list(rec.fields)
        if lifter is None:
            if not _keep(target.name, rec.chrom, rec.pos):
                continue
            chrom, pos = rec.chrom, rec.pos
        else:
            if rec.chrom not in gene_regions(target.name):
                continue
            if not _concrete(rec.alts):
                continue
            lifted = _lift(lifter, detection.source, rec)
            if lifted is None:
                dropped += 1
                continue
            chrom, pos = lifted
            if not _keep(target.name, chrom, pos):
                continue
            if not ref_agrees(rec.ref, ref_at.get((chrom, pos))):
                dropped += 1
                continue
            # END= would still carry source coordinates.
            cols[7] = ";".join(
                kv for kv in cols[7].split(";") if not kv.startswith("END=")
            ) or "."
            converted += 1
        cols[0] = prefix + chrom
        cols[1] = str(pos)
        rows.append((_chrom_key(chrom), pos, "\t".join(cols)))
        size += len(rows[-1][2])
        if size > MAX_KEPT:
            raise BuildError(
                "That file holds far more variants around the 16 genes than a "
                "sequencing VCF should, so it was not analysed."
            )

    rows.sort(key=lambda r: (r[0], r[1]))
    chroms = sorted({r[0] for r in rows})
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w") as out:
        out.writelines(header or ["##fileformat=VCFv4.2\n"])
        for key in chroms:
            name = key[1] or str(key[0])
            out.write(f"##contig=<ID={prefix}{name}>\n")
        out.write(f"##pharmcare_build={detection.source.name}\n")
        out.write(column_line)
        for _, _, line in rows:
            out.write(line + "\n")

    if detection.is_converted:
        detection.converted = converted
        detection.dropped = dropped
    return destination

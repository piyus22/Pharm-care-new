"""Genotype calls the reads behind them hardly support.

A person has two copies of a gene, so a mixed site shows each allele in about
half of the reads. CYP2D6 has a near twin, CYP2D7, and some people carry hybrids
of the two. Reads from those land on CYP2D6 and look like dozens of extra mixed
sites, each seen in a sixth of the reads. A variant caller may pass them, and
PyPGx takes every genotype at its word. For NA12878 that turned *3/*4, Poor
Metabolizer, into *20/*86, Indeterminate.

Such calls are not simply removed: an uneven call can be real. Each gene that
has them is read twice (see :func:`app.pgx.pipeline.run`), once as given and
once with the weaker allele left out, and the two answers are compared.
"""

from __future__ import annotations

import functools
import math
import re
from pathlib import Path

#: Below this share of the reads, one allele of a mixed call is faint. Two
#: copies give a half, and one of three copies a third.
FAINT = 0.22
#: And chance alone must be this unlikely to split two equal copies so
#: unevenly. With 24 reads, 4 against 20 still happens to real mixed sites.
CHANCE = 1e-4


@functools.cache
def _by_chance(few: int, reads: int) -> float:
    """How often ``few`` or fewer of ``reads`` come from one of two copies."""
    if reads > 200:
        return 0.0  # a faint share of that many is never chance
    return sum(math.comb(reads, k) for k in range(few + 1)) / 2**reads


def _settle(form: list[str], call: str) -> str | None:
    """``call`` with its faint allele replaced by the other one, or None."""
    parts = call.split(":")
    if "AD" not in form or form[0] != "GT" or len(parts) <= form.index("AD"):
        return None
    alleles = re.fullmatch(r"(\d+)([/|])(\d+)", parts[0])
    if not alleles or alleles[1] == alleles[3]:
        return None
    try:
        depths = [int(d) for d in parts[form.index("AD")].split(",")]
        first, second = depths[int(alleles[1])], depths[int(alleles[3])]
    except (ValueError, IndexError):
        return None  # the caller left a depth out
    few, reads = min(first, second), first + second
    if few >= FAINT * reads or _by_chance(few, reads) > CHANCE:
        return None
    kept = alleles[1] if first > second else alleles[3]
    return ":".join([f"{kept}{alleles[2]}{kept}", *parts[1:]])


@functools.cache
def deciding(gene: str, assembly: str) -> frozenset[int]:
    """Positions PyPGx names the alleles of ``gene`` by, and their neighbours.

    The same insertion or deletion can be written a few bases apart.
    """
    from pypgx.api import core

    table = core.load_variant_table()
    rows = table[table.Gene == gene]
    spots = {int(p) for p in rows[f"{assembly}Position"].dropna()}
    for names in rows[f"{assembly}Synonym"].dropna():
        spots |= {int(n.split("-")[1]) for n in names.split(",")}
    return frozenset(p + d for p in spots for d in range(-5, 6))


def without_faint(source: Path, region: str, spots: frozenset[int], target: Path) -> set[str]:
    """Write ``region`` of an indexed VCF to ``target`` without faint alleles.

    Returns the samples with a faint allele at one of ``spots``; the rest
    cannot change a result. Nothing is written if there are none.
    """
    import pysam

    touched: set[int] = set()
    lines: list[str] = []
    with pysam.TabixFile(str(source)) as table:
        header = list(table.header)
        chrom, _, span = region.partition(":")
        start, _, end = span.partition("-")
        name = next((c for c in table.contigs if c.removeprefix("chr") == chrom), None)
        if name is None:
            return set()
        for line in table.fetch(name, int(start) - 1, int(end)):
            cols = line.split("\t")
            form = cols[8].split(":") if len(cols) > 9 else []
            for i in range(9, len(cols)):
                settled = _settle(form, cols[i])
                if settled:
                    cols[i] = settled
                    if int(cols[1]) in spots:
                        touched.add(i - 9)
            # A site nobody varies at any more says nothing; PyPGx reads a
            # missing site as the reference.
            if any(set(re.split(r"[/|]", c.split(":", 1)[0])) != {"0"} for c in cols[9:]):
                lines.append("\t".join(cols))
    if not touched:
        return set()
    target.write_text("\n".join([*header, *lines]) + "\n")
    names = header[-1].split("\t")[9:]
    return {names[i] for i in touched}

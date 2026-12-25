#!/usr/bin/env python3
"""Reduce a whole-genome VCF to just the pharmacogene regions.

Why this exists
---------------
A whole-genome VCF is 1-10 GB. The regions that matter for pharmacogenomics
total a few hundred kilobases. Uploading the whole file is slow, expensive
to store even briefly, and exceeds the request limits of every free host --
which is why v1's 5 MB upload cap could never have accepted the whole-genome
input its README asked for.

Running this first typically produces a file well under 1 MB. It also means
the only genomic data that ever leaves your machine is the handful of genes
actually needed to answer your question, rather than your entire genome.

Usage
-----
    # Every gene the application supports
    python tools/slice_vcf.py genome.vcf.gz -o pgx.vcf.gz

    # Only what a specific drug needs
    python tools/slice_vcf.py genome.vcf.gz -o pgx.vcf.gz --drug codeine

    # Specific genes, GRCh37 input
    python tools/slice_vcf.py genome.vcf.gz -o pgx.vcf.gz \
        --genes CYP2D6 CYP2C19 --assembly GRCh37

Requires bgzip and tabix (htslib) on PATH, and an indexed input.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

# Genes the application can report on. Kept in sync with the CPIC table by
# scripts/check_genes.py; hardcoded here so this script runs standalone.
DEFAULT_GENES = [
    "ABCG2", "CACNA1S", "CFTR", "CYP2B6", "CYP2C19", "CYP2C9", "CYP2D6",
    "CYP3A5", "DPYD", "F5", "IFNL3", "NUDT15", "RYR1", "SLCO1B1", "TPMT",
    "UGT1A1",
]

#: Extra bases either side of each gene. Star-allele definitions include
#: upstream regulatory variants, so a bare gene body is not enough.
DEFAULT_PADDING = 20_000


def fail(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(1)


def require_tools() -> None:
    missing = [t for t in ("bgzip", "tabix") if shutil.which(t) is None]
    if missing:
        fail(
            f"missing required tool(s): {', '.join(missing)}. "
            f"Install htslib (macOS: brew install htslib; "
            f"Debian/Ubuntu: apt install tabix)."
        )


def resolve_regions(
    genes: list[str], assembly: str, padding: int
) -> list[tuple[str, str]]:
    """Return (gene, region) pairs, asking PyPGx for coordinates."""
    try:
        from pypgx.api import core
    except ImportError:
        fail("PyPGx is required to look up gene coordinates: pip install pypgx")

    regions: list[tuple[str, str]] = []
    for gene in genes:
        try:
            raw = core.get_region(gene, assembly=assembly)
        except Exception as exc:  # noqa: BLE001
            print(f"  skipping {gene}: {exc}", file=sys.stderr)
            continue
        chrom, _, span = raw.partition(":")
        start_s, _, end_s = span.partition("-")
        start = max(1, int(start_s) - padding)
        end = int(end_s) + padding
        regions.append((gene, f"{chrom}:{start}-{end}"))
    return regions


def contig_style(vcf: Path) -> str:
    """Detect whether contigs are named '1' or 'chr1'."""
    try:
        out = subprocess.run(
            ["tabix", "-l", str(vcf)],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "plain"
    return "chr" if any(line.startswith("chr") for line in out.splitlines()) else "plain"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("vcf", type=Path, help="input VCF (bgzipped and indexed)")
    parser.add_argument(
        "-o", "--output", type=Path, required=True, help="output .vcf.gz path"
    )
    parser.add_argument(
        "--genes", nargs="+", metavar="GENE",
        help="genes to keep (default: all supported)",
    )
    parser.add_argument(
        "--drug", help="keep only the genes needed for this drug",
    )
    parser.add_argument(
        "--assembly", default="GRCh38", choices=["GRCh37", "GRCh38"],
        help="assembly of the INPUT vcf (default: GRCh38)",
    )
    parser.add_argument(
        "--padding", type=int, default=DEFAULT_PADDING,
        help=f"bases of flanking sequence (default: {DEFAULT_PADDING})",
    )
    args = parser.parse_args()

    require_tools()

    if not args.vcf.exists():
        fail(f"{args.vcf} does not exist")

    index_candidates = [
        args.vcf.with_suffix(args.vcf.suffix + ".tbi"),
        args.vcf.with_suffix(args.vcf.suffix + ".csi"),
    ]
    if not any(p.exists() for p in index_candidates):
        print(f"No index found; creating one for {args.vcf.name} ...")
        subprocess.run(["tabix", "-p", "vcf", str(args.vcf)], check=True)

    genes = args.genes or DEFAULT_GENES
    if args.drug:
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from app.pgx.catalog import get_catalog

            genes = list(get_catalog().get(args.drug).genes)
            print(f"Drug {args.drug!r} requires: {', '.join(genes)}")
        except Exception as exc:  # noqa: BLE001
            fail(f"could not resolve genes for drug {args.drug!r}: {exc}")

    regions = resolve_regions([g.upper() for g in genes], args.assembly, args.padding)
    if not regions:
        fail("no usable gene regions were resolved")

    if contig_style(args.vcf) == "chr":
        regions = [(g, f"chr{r}") for g, r in regions]
        print("Detected 'chr'-prefixed contig names.")

    print(f"Extracting {len(regions)} region(s) from {args.vcf.name} ...")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.output.with_suffix(".tmp.vcf")

    # tabix -h emits the header once, then records for each region in turn.
    with tmp.open("wb") as out:
        result = subprocess.run(
            ["tabix", "-h", str(args.vcf), *[r for _, r in regions]],
            stdout=out,
            stderr=subprocess.PIPE,
        )
    if result.returncode != 0:
        tmp.unlink(missing_ok=True)
        fail(
            f"tabix failed: {result.stderr.decode(errors='replace').strip()[:400]}\n"
            f"If this mentions unknown contigs, the --assembly setting is "
            f"probably wrong for this file."
        )

    records = sum(
        1
        for line in tmp.read_text(errors="replace").splitlines()
        if line and not line.startswith("#")
    )
    if records == 0:
        tmp.unlink(missing_ok=True)
        fail(
            "no variants were found in any target region. The input is "
            "probably aligned to a different assembly than --assembly says, "
            "or does not cover these genes."
        )

    with args.output.open("wb") as out:
        subprocess.run(["bgzip", "-c", str(tmp)], stdout=out, check=True)
    tmp.unlink(missing_ok=True)
    subprocess.run(["tabix", "-p", "vcf", str(args.output)], check=True)

    before = args.vcf.stat().st_size
    after = args.output.stat().st_size
    print(
        f"\nDone: {records:,} variants -> {args.output}\n"
        f"  {before / 1e6:,.1f} MB  ->  {after / 1e6:,.3f} MB "
        f"({before / max(after, 1):,.0f}x smaller)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

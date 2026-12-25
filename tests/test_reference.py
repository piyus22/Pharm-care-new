"""Genome build handling: naming, header hints, detection and conversion.

Unit tests here need nothing installed. Tests that read the reference panels
or run PyPGx live at the bottom and skip without the bundle.
"""

from __future__ import annotations

import gzip
import shutil
from pathlib import Path

import pytest

from app.pgx import pipeline, reference, vcf
from app.pgx.catalog import get_catalog
from app.pgx.reference import canonical_chrom, header_hint
from app.pgx.service import analyse

EXAMPLES = Path(__file__).resolve().parents[1] / "data" / "example"


# -- naming -------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("chr1", "1"), ("1", "1"), ("CHR22", "22"), ("Chr10", "10"),
        ("chrX", "X"), ("y", "Y"), ("chrM", "MT"), ("MT", "MT"),
        ("NC_000001.11", "1"), ("NC_000001.10", "1"), ("NC_000022.11", "22"),
        ("NC_000023.10", "X"), ("NC_000024.10", "Y"),
        ("chr1_KI270706v1_random", None), ("chrUn_GL000220v1", None),
        ("GL000192.1", None), ("hs37d5", None), ("NC_012920.1", None),
    ],
)
def test_canonical_chrom(name, expected):
    assert canonical_chrom(name) == expected


# -- header hints ---------------------------------------------------------


def _vcf(tmp_path, header_lines, body=""):
    path = tmp_path / "h.vcf"
    path.write_text(
        "##fileformat=VCFv4.2\n" + "".join(header_lines)
        + "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\n" + body
    )
    return path


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("##contig=<ID=1,length=249250621>\n", "GRCh37"),
        ("##contig=<ID=chr1,length=248956422>\n", "GRCh38"),
        ("##contig=<ID=NC_000022.11,length=50818468>\n", "GRCh38"),
        ("##contig=<ID=chr22,length=51324926>\n", "T2T-CHM13"),
        ("##reference=file:///ref/hs37d5.fa.gz\n", "GRCh37"),
        ("##reference=file:///ref/human_g1k_v37.fasta\n", "GRCh37"),
        ("##reference=file:///ref/GRCh38_full_analysis_set.fa\n", "GRCh38"),
        ("##reference=file:///ref/chm13v2.0.fa\n", "T2T-CHM13"),
        ("##reference=file:///ref/hg18.fa\n", "NCBI36"),
        ("##contig=<ID=chr4>\n", None),
        ("##source=someCaller\n", None),
    ],
)
def test_header_hint(tmp_path, header, expected):
    assert header_hint(_vcf(tmp_path, [header])) == expected


# -- conversion mechanics -------------------------------------------------


def _chain(path: Path, chrom: str, size: int, offset: int, strand: str = "+"):
    """A one-block chain: source position p maps to p - offset on GRCh38."""
    path.write_text(
        f"chain 1000 {chrom} {size + offset} + {offset} {size + offset} "
        f"{chrom} {size} {strand} 0 {size} 1\n{size}\n\n"
    )
    return path


def test_lift_maps_forward_strand(tmp_path):
    from pyliftover import LiftOver

    lifter = LiftOver(str(_chain(tmp_path / "c.chain", "chr22", 50_000_000, 1_000_000)))
    rec = reference.Record("22", 43_000_000, "C", ("T",), ())
    assert reference._lift(lifter, None, rec) == ("22", 42_000_000)


def test_lift_refuses_reverse_strand(tmp_path):
    """A reverse-strand mapping is dropped, not repaired."""
    from pyliftover import LiftOver

    lifter = LiftOver(str(_chain(tmp_path / "c.chain", "chr22", 50_000_000, 1_000_000, "-")))
    rec = reference.Record("22", 43_000_000, "C", ("T",), ())
    assert reference._lift(lifter, None, rec) is None


def test_lift_refuses_variant_across_chain_end(tmp_path):
    """Both ends of REF must convert, the same distance apart."""
    from pyliftover import LiftOver

    lifter = LiftOver(str(_chain(tmp_path / "c.chain", "chr22", 1_000, 1_000_000)))
    rec = reference.Record("22", 1_000_999, "ACGT", ("A",), ())
    assert reference._lift(lifter, None, rec) is None


# -- with the reference bundle --------------------------------------------

_ready = not (
    any(pipeline.check_bundle(get_catalog().genes(), assembly=b) for b in ("GRCh37", "GRCh38"))
    or vcf.check_tools()
    or shutil.which("java") is None
)
needs_bundle = pytest.mark.skipif(not _ready, reason="needs both reference builds, htslib and Java")


def _rewrite(src: Path, dest: Path, rename, header_extra: str = "") -> Path:
    """Copy a VCF with renamed contigs and optional extra header lines."""
    with gzip.open(src, "rt") as handle, dest.open("w") as out:
        for line in handle:
            if line.startswith("##contig"):
                continue
            if line.startswith("#CHROM"):
                out.write(header_extra)
                out.write(line)
            elif line.startswith("#"):
                out.write(line)
            else:
                cols = line.split("\t")
                cols[0] = rename(cols[0])
                out.write("\t".join(cols))
    return dest


def _genotype(tmp_path, upload: Path, drug: str):
    work = tmp_path / f"w-{drug}-{upload.stem}"
    return analyse(catalog=get_catalog(), drug_names=[drug], upload=upload, workdir=work)[0]


TRUTH = {  # HG00096, from the GRCh38 file
    "clopidogrel": {"CYP2C19": "*1/*2"},
    "amitriptyline": {"CYP2C19": "*1/*2", "CYP2D6": "*1/*4"},
    "simvastatin": {"SLCO1B1": "*1/*5"},
}


def _alleles(report):
    return {c.gene: c.star_alleles for c in report.calls}


@needs_bundle
@pytest.mark.parametrize("drug", sorted(TRUTH))
@pytest.mark.parametrize(
    "variant",
    ["grch38", "grch38-no-chr", "grch38-refseq", "grch37", "hg19-chr"],
)
def test_same_person_same_answer_on_every_build(tmp_path, drug, variant):
    """Invariant I18: the build is read from the variants, never assumed.

    The same genome on GRCh37 or GRCh38, in any common chromosome naming,
    must give the same star alleles. Before this, a GRCh37 file run as
    GRCh38 returned CYP2C19 *38/*38 Normal for this person, who is *1/*2
    Intermediate, with no error.
    """
    b38, b37 = EXAMPLES / "example.vcf.gz", EXAMPLES / "example-grch37.vcf.gz"
    files = {
        "grch38": lambda: b38,
        "grch38-no-chr": lambda: _rewrite(b38, tmp_path / "a.vcf", lambda c: c.removeprefix("chr")),
        "grch38-refseq": lambda: _rewrite(
            b38, tmp_path / "b.vcf", lambda c: f"NC_0000{int(c.removeprefix('chr')):02d}.11"
        ),
        "grch37": lambda: b37,
        "hg19-chr": lambda: _rewrite(b37, tmp_path / "c.vcf", lambda c: "chr" + c),
    }
    report = _genotype(tmp_path, files[variant](), drug)
    assert _alleles(report) == TRUTH[drug]
    expected = "GRCh37" if variant.startswith(("grch37", "hg19")) else "GRCh38"
    assert expected in report.build


@needs_bundle
def test_variants_overrule_a_wrong_header(tmp_path):
    lying = _rewrite(
        EXAMPLES / "example-grch37.vcf.gz", tmp_path / "lie.vcf", lambda c: c,
        header_extra="##reference=file:///refs/GRCh38_full_analysis_set.fa\n",
    )
    report = _genotype(tmp_path, lying, "clopidogrel")
    assert _alleles(report) == TRUTH["clopidogrel"]
    assert any("header names GRCh38" in n for n in report.build_notes)


@needs_bundle
def test_file_outside_every_gene_region_is_refused(tmp_path):
    off = _vcf(tmp_path, [], "chr3\t1000000\t.\tA\tG\t.\tPASS\t.\tGT\t0/1\n")
    with pytest.raises(vcf.VcfError, match="No variants were found"):
        analyse(catalog=get_catalog(), drug_names=["codeine"], upload=off, workdir=tmp_path / "w")


@needs_bundle
def test_unrecognised_coordinates_are_refused_not_guessed(tmp_path):
    """Variants in gene regions that match no build's panel: refuse."""
    import random

    rng = random.Random(3)
    start, end, _ = reference.gene_regions("GRCh38")["22"][0]
    body = "".join(
        f"chr22\t{rng.randint(start, end)}\t.\tA\tG\t.\tPASS\t.\tGT\t0/1\n" for _ in range(30)
    )
    with pytest.raises(vcf.VcfError, match="could not be established"):
        analyse(catalog=get_catalog(), drug_names=["codeine"],
                upload=_vcf(tmp_path, [], body), workdir=tmp_path / "w")


@needs_bundle
def test_converted_build_matches_native_result(tmp_path, monkeypatch):
    """Invariant I22: conversion is exercised end to end, and marked.

    A synthetic build is GRCh38 shifted by 1 Mb, with a chain file that
    shifts it back. Detection must reject both native builds, find the
    synthetic one, convert, and reach the same star alleles as the GRCh38
    file -- and the report must say it was converted.
    """
    offset = 1_000_000
    chains = tmp_path / "chains"
    chains.mkdir()
    sizes = {"10": 133_797_422, "22": 50_818_468, "12": 133_275_309}
    with (chains / "shifted.chain").open("w") as out:
        for i, (chrom, size) in enumerate(sizes.items(), start=1):
            out.write(
                f"chain 1000 chr{chrom} {size + offset} + {offset} {size + offset} "
                f"chr{chrom} {size} + 0 {size} {i}\n{size}\n\n"
            )
    shifted = reference.Build("Shifted", "Shifted test build", False, "shifted.chain", ("shifted",))
    monkeypatch.setenv("CHAIN_DIR", str(chains))
    monkeypatch.setattr(reference, "CONVERTED_BUILDS", (shifted,))
    monkeypatch.setattr(reference, "ALL_BUILDS", reference.NATIVE_BUILDS + (shifted,))
    monkeypatch.setitem(reference.BY_NAME, "Shifted", shifted)

    upload = _rewrite(EXAMPLES / "example.vcf.gz", tmp_path / "s.vcf", lambda c: c)
    lines = upload.read_text().splitlines(keepends=True)
    with upload.open("w") as out:
        for line in lines:
            if line.startswith("#"):
                out.write(line)
                continue
            cols = line.split("\t")
            if cols[0].removeprefix("chr") in sizes:
                cols[1] = str(int(cols[1]) + offset)
                out.write("\t".join(cols))

    for drug in ("clopidogrel", "amitriptyline"):
        report = _genotype(tmp_path, upload, drug)
        assert _alleles(report) == TRUTH[drug]
        assert report.converted_from == "Shifted test build"
        assert report.dropped_variants == 0
        assert "Converted from Shifted test build" in report.build
        assert report.provisional


def test_every_converted_result_is_provisional():
    """Even with nothing dropped: reference-base swaps are invisible."""
    from app.pgx.service import Report

    report = Report(drug="x", gene_label="CYP2C19", sample="s",
                    converted_from="T2T-CHM13", dropped_variants=0)
    assert report.provisional
    assert not Report(drug="x", gene_label="CYP2C19", sample="s").provisional


@pytest.mark.parametrize(
    ("ref", "known", "agrees"),
    [
        ("C", None, True),
        ("C", frozenset({"C", "CA", "CAA"}), True),
        ("CAAA", frozenset({"CA", "CAA"}), True),   # longer, same sequence
        ("CT", frozenset({"CA", "CAA"}), False),    # disagrees at base 2
        ("G", frozenset({"C"}), False),
    ],
)
def test_ref_check_accepts_every_valid_representation(ref, known, agrees):
    """Several REF strings at one position are all valid; check agreement."""
    assert reference.ref_agrees(ref, known) is agrees

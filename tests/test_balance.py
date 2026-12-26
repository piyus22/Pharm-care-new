"""Calls the reads hardly support (I28). The file is NA12878, a public reference
person from Genome in a Bottle, whose published CYP2D6 result is *3/*68+*4."""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest

from app.pgx import pipeline, vcf
from app.pgx.balance import _settle
from app.pgx.catalog import get_catalog
from app.pgx.guidance import Action
from app.pgx.pipeline import GenotypeResult
from app.pgx.service import _build_report, analyse

FAINT = Path(__file__).parent / "data" / "faint-cyp2d6.vcf"
FORM = ["GT", "AD", "DP"]

needs_pypgx = pytest.mark.skipif(
    bool(pipeline.check_bundle(["CYP2D6"])) or bool(vcf.check_tools()) or shutil.which("java") is None,
    reason="needs the reference bundle, htslib and Java",
)


@pytest.mark.parametrize(
    ("call", "settled"),
    [
        ("0/1:64,10:74", "0/0"),  # a sixth of the reads: another gene's
        ("0|1:64,10:74", "0|0"),
        ("0/1:10,64:74", "1/1"),
        ("1/2:0,60,9:69", "1/1"),
        ("0/1:22,48:70", None),  # uneven, but as three copies would be
        ("0/1:4,20:24", None),  # chance does this to real mixed sites
        ("0/1:9,2:11", None),
        ("1/1:9,64:73", None),
        ("0/1:.:74", None),
        ("0/1", None),
        ("./.:0,0:0", None),
        ("0/7:64,10:74", None),
        ("0/1:9000000000,8000000000:9", None),
    ],
)
def test_which_calls_are_faint(call, settled):
    began = time.monotonic()
    got = _settle(FORM, call)
    assert (got and got.split(":")[0]) == settled
    assert time.monotonic() - began < 1


def test_a_gene_read_two_ways_is_not_answered():
    """Neither reading may reach the page as a result, whichever is milder."""
    drug = get_catalog().get("codeine")
    normal = GenotypeResult("CYP2D6", "S1", "*1/*1", "Normal Metabolizer")
    poor = GenotypeResult("CYP2D6", "S1", "*3/*4", "Poor Metabolizer")
    for first, second in ((normal, poor), (poor, normal)):
        first = GenotypeResult("CYP2D6", "S1", first.genotype, first.phenotype, otherwise=second)
        report = _build_report(drug=drug, sample="S1", per_gene={"CYP2D6": [first]}, failures={})
        assert not report.resolved and not report.usual
        assert report.action is Action.NONE
        assert "too faint" in report.calls[0].note


@needs_pypgx
def test_faint_signals_are_found_and_explained(tmp_path):
    (result,) = pipeline.run(
        gene="CYP2D6", variants=vcf.prepare(FAINT, tmp_path).path, workdir=tmp_path / "gene"
    )
    assert (result.genotype, result.phenotype) == ("*20/*86", "Indeterminate")
    assert (result.otherwise.genotype, result.otherwise.phenotype) == ("*3/*4", "Poor Metabolizer")

    (report,) = analyse(
        catalog=get_catalog(), drug_names=["codeine"], upload=FAINT, workdir=tmp_path / "job"
    )
    assert not report.resolved and "too faint" in report.calls[0].note

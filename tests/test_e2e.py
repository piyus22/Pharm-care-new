"""End-to-end genotyping against the shipped test VCFs.

The rest of the suite never runs PyPGx: it needs Java, htslib and the 49 MB
reference bundle. That left the actual product untested in CI, and every
pipeline defect so far (pandas 3.x, the closed upload stream, the missing
work directory) was found by hand. CI now fetches the bundle and runs these.

Skipped, not failed, where the bundle or tools are absent, so the fast suite
still runs anywhere.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.pgx import pipeline, vcf
from app.pgx.catalog import get_catalog
from app.pgx.guidance import Action
from app.pgx.service import analyse

EXAMPLES = Path(__file__).resolve().parents[1] / "data" / "example"

_missing = pipeline.check_bundle(["CYP2C19", "CYP2D6", "DPYD", "NUDT15", "TPMT"])
pytestmark = pytest.mark.skipif(
    bool(_missing) or bool(vcf.check_tools()) or shutil.which("java") is None,
    reason="needs the reference bundle, htslib and Java",
)


def run(tmp_path, filename, drug):
    tmp_path.mkdir(parents=True, exist_ok=True)
    upload = tmp_path / "upload.vcf.gz"
    shutil.copy(EXAMPLES / filename, upload)
    return analyse(
        catalog=get_catalog(), drug_names=[drug], upload=upload,
        workdir=tmp_path / "work",
    )[0]


@pytest.mark.parametrize(
    ("filename", "drug", "alleles", "action"),
    [
        ("example.vcf.gz", "clopidogrel", {"CYP2C19": "*1/*2"}, Action.AVOID),
        ("example.vcf.gz", "amitriptyline",
         {"CYP2C19": "*1/*2", "CYP2D6": "*1/*4"}, Action.ADJUST),
        ("example.vcf.gz", "azathioprine",
         {"NUDT15": "*1/*1", "TPMT": "*1/*1"}, Action.STANDARD),
        ("example-poor-metaboliser.vcf.gz", "codeine", {"CYP2D6": "*4/*4"}, Action.AVOID),
        ("example-dpyd.vcf.gz", "fluorouracil", None, Action.ADJUST),
    ],
)
def test_known_results(tmp_path, filename, drug, alleles, action):
    report = run(tmp_path, filename, drug)
    assert report.resolved
    assert report.action is action
    if alleles:
        assert {c.gene: c.star_alleles for c in report.calls} == alleles


def test_phasing_does_not_change_the_answer(tmp_path):
    """The unphased file makes Beagle run; the diplotype must match."""
    phased = run(tmp_path / "a", "example.vcf.gz", "amitriptyline")
    unphased = run(tmp_path / "b", "example-unphased.vcf.gz", "amitriptyline")
    assert [c.star_alleles for c in phased.calls] == [c.star_alleles for c in unphased.calls]
    assert phased.action is unphased.action


def test_cyp2d6_result_is_provisional(tmp_path):
    assert run(tmp_path, "example.vcf.gz", "codeine").provisional


def test_unsorted_input_is_accepted(tmp_path):
    """A VCF out of coordinate order must still genotype.

    Hand-made and text-sorted files put position 103468336 before 10689942
    (string order), and tabix refuses to index them. The upload is re-sorted
    numerically by ``reference.normalise`` before anything is indexed; this
    guards that step. Records are shuffled across chromosomes as well.
    """
    import gzip
    import random

    tmp_path.mkdir(parents=True, exist_ok=True)
    with gzip.open(EXAMPLES / "example.vcf.gz", "rt") as handle:
        lines = handle.readlines()
    header = [line for line in lines if line.startswith("#")]
    body = [line for line in lines if not line.startswith("#")]
    random.Random(7).shuffle(body)
    upload = tmp_path / "upload.vcf"
    upload.write_text("".join(header + body))

    report = analyse(
        catalog=get_catalog(), drug_names=["clopidogrel"], upload=upload,
        workdir=tmp_path / "work",
    )[0]
    assert {c.gene: c.star_alleles for c in report.calls} == {"CYP2C19": "*1/*2"}
    assert report.action is Action.AVOID

"""Tests for the drug catalogue and two-gene lookup."""

from __future__ import annotations

import pytest

from app.pgx.catalog import UnknownDrugError, get_catalog, normalise_phenotype
from app.pgx.guidance import Action


@pytest.fixture(scope="module")
def catalog():
    return get_catalog()


def test_catalog_loads(catalog):
    assert len(catalog) == 59
    assert len(catalog.genes()) == 16


def test_drug_list_is_generated_not_hardcoded(catalog):
    """v1 hardcoded 61 <option> tags; two were absent from the CPIC table.

    Paracetamol and Acetaminophen were the first two options, so the default
    submission always produced a blank results page.
    """
    names = {d.name.casefold() for d in catalog.drugs()}
    assert "paracetamol" not in names
    assert "acetaminophen" not in names
    assert "codeine" in names


def test_unknown_drug_raises_rather_than_returning_empty(catalog):
    with pytest.raises(UnknownDrugError):
        catalog.get("Paracetamol")
    with pytest.raises(UnknownDrugError):
        catalog.get("not-a-real-drug")


def test_every_drug_has_at_least_one_gene_and_recommendation(catalog):
    for drug in catalog.drugs():
        assert drug.genes, drug.name
        assert drug.recommendations, drug.name


# -- the two-gene bug ----------------------------------------------------


def test_seventeen_drugs_need_two_genes(catalog):
    """v1 only ever genotyped Gene1, silently discarding the second."""
    two = catalog.two_gene_drugs()
    assert len(two) == 17
    names = {d.name for d in two}
    assert {"amitriptyline", "azathioprine", "succinylcholine"} <= names


def test_azathioprine_depends_on_both_genes(catalog):
    """The case where v1's answer could invert the clinical action.

    v1 filtered on NUDT15 alone, got several contradictory rows back, and
    resolved them with drop_duplicates(keep='first') -- returning normal
    dosing to a TPMT Poor Metabolizer, for whom CPIC advises a different
    drug entirely.
    """
    drug = catalog.get("azathioprine")
    assert drug.genes == ("NUDT15", "TPMT")

    normal = drug.lookup("Normal Metabolizer", "Normal Metabolizer")
    intermediate = drug.lookup("Normal Metabolizer", "Intermediate Metabolizer")
    poor = drug.lookup("Normal Metabolizer", "Poor Metabolizer")

    assert normal.guidance.action is Action.STANDARD
    assert intermediate.guidance.action is Action.ADJUST
    assert poor.guidance.action is Action.ALTERNATIVE

    # The whole point: same primary phenotype, materially different advice.
    actions = {normal.guidance.action, intermediate.guidance.action, poor.guidance.action}
    assert len(actions) == 3


def test_amitriptyline_second_gene_changes_the_answer(catalog):
    drug = catalog.get("amitriptyline")
    assert drug.genes == ("CYP2C19", "CYP2D6")
    assert drug.lookup("Normal Metabolizer", "Normal Metabolizer").guidance.action is Action.STANDARD
    assert drug.lookup("Normal Metabolizer", "Ultrarapid Metabolizer").guidance.action is Action.AVOID
    assert drug.lookup("Normal Metabolizer", "Poor Metabolizer").guidance.action is Action.AVOID


def test_worst_case_is_the_most_restrictive_possibility(catalog):
    drug = catalog.get("amitriptyline")
    assert drug.worst_case("Normal Metabolizer").action is Action.AVOID


def test_lookup_returns_none_for_unmatched_combination(catalog):
    drug = catalog.get("amitriptyline")
    assert drug.lookup("Normal Metabolizer", "Not A Real Phenotype") is None


def test_single_gene_drug_unaffected(catalog):
    drug = catalog.get("codeine")
    assert drug.genes == ("CYP2D6",)
    assert not drug.needs_two_genes
    assert drug.lookup("Ultrarapid Metabolizer").guidance.action is Action.AVOID


# -- phenotype matching --------------------------------------------------


def test_phenotype_matching_tolerates_case_and_whitespace(catalog):
    """v1 compared phenotype strings with ==, so any drift yielded a blank page."""
    drug = catalog.get("codeine")
    baseline = drug.lookup("Ultrarapid Metabolizer")
    for variant in ("ultrarapid metabolizer", "  Ultrarapid   Metabolizer  ", "ULTRARAPID METABOLIZER"):
        assert drug.lookup(variant) == baseline


def test_normalise_phenotype_handles_nullish():
    for value in (None, "", "None", "nan", "  ", "N/A"):
        assert normalise_phenotype(value) == ""


def test_guideline_metadata_is_attached(catalog):
    """Results link to their source, so a reader can check the classification."""
    with_urls = [d for d in catalog.drugs() if d.guideline_url]
    assert len(with_urls) > 40
    assert all(d.guideline_url.startswith("https://") for d in with_urls)

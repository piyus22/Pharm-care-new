"""Tests for the recommendation classifier.

The regression cases below are the specific drug/phenotype pairs where v1's
``Take it! / Leave it!`` heuristic contradicted the CPIC text sitting on the
same row. They are the reason this module exists, so they are asserted
explicitly rather than only in aggregate.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from app.pgx.guidance import Action, classify, classify_all

DATA = Path(__file__).resolve().parents[1] / "data" / "recommendations.csv"


@pytest.fixture(scope="module")
def rows() -> list[dict]:
    with DATA.open() as handle:
        return list(csv.DictReader(handle))


def find(rows: list[dict], drug: str, phenotype1: str, phenotype2: str = "") -> str:
    for row in rows:
        p2 = (row["Phenotype2"] or "").strip()
        p2 = "" if p2.lower() == "none" else p2
        if row["Drug"] == drug and row["Phenotype1"] == phenotype1 and p2 == phenotype2:
            return row["Recommendation"]
    raise AssertionError(f"no row for {drug} / {phenotype1!r} / {phenotype2!r}")


# -- v1 regression cases -------------------------------------------------


@pytest.mark.parametrize(
    ("drug", "phenotype1", "phenotype2", "expected"),
    [
        # v1 said "Take it!" for all of these. CPIC does not.
        ("amitriptyline", "Normal Metabolizer", "Ultrarapid Metabolizer", Action.AVOID),
        ("amitriptyline", "Normal Metabolizer", "Poor Metabolizer", Action.AVOID),
        ("voriconazole", "Rapid Metabolizer", "", Action.ALTERNATIVE),
        ("citalopram", "Rapid Metabolizer", "", Action.ALTERNATIVE),
        ("escitalopram", "Rapid Metabolizer", "", Action.ALTERNATIVE),
        # v1 said "Leave it!" for all of these. CPIC is fine with them.
        ("atorvastatin", "Normal Function", "", Action.STANDARD),
        ("simvastatin", "Normal Function", "", Action.STANDARD),
        ("rosuvastatin", "Normal Function", "Normal Function", Action.STANDARD),
        ("ivacaftor", "Favorable Response", "", Action.STANDARD),
        # v1 got these right only by accident.
        ("codeine", "Ultrarapid Metabolizer", "", Action.AVOID),
        ("codeine", "Poor Metabolizer", "", Action.AVOID),
        ("ivacaftor", "Unfavorable Response", "", Action.AVOID),
        ("tamoxifen", "Poor Metabolizer", "", Action.ALTERNATIVE),
        # Labels that contradicted CPIC's own sentence until 2026-12-25.
        ("atazanavir", "Normal Metabolizer", "", Action.STANDARD),
        ("atazanavir", "Intermediate Metabolizer", "", Action.STANDARD),
        ("tamoxifen", "Normal Metabolizer", "", Action.STANDARD),
        ("tamoxifen", "Ultrarapid Metabolizer", "", Action.STANDARD),
        ("tamoxifen", "Intermediate Metabolizer", "", Action.ALTERNATIVE),
        ("mercaptopurine", "Normal Metabolizer", "Normal Metabolizer", Action.STANDARD),
        ("thioguanine", "Normal Metabolizer", "Normal Metabolizer", Action.STANDARD),
        ("mercaptopurine", "Normal Metabolizer", "Indeterminate", Action.ADJUST),
        ("thioguanine", "Indeterminate", "Normal Metabolizer", Action.ADJUST),
        ("atorvastatin", "Decreased Function", "", Action.ADJUST),
        ("atorvastatin", "Poor Function", "", Action.ADJUST),
        ("rosuvastatin", "Normal Function", "Poor Function", Action.ADJUST),
    ],
)
def test_v1_regressions(rows, drug, phenotype1, phenotype2, expected):
    text = find(rows, drug, phenotype1, phenotype2)
    assert classify(text).action is expected


# -- safety invariants ---------------------------------------------------


def test_no_reassuring_label_over_avoidance_language(rows):
    """A recommendation that says 'avoid' must never read as standard dosing.

    This is the single most important property in the codebase. If it ever
    fails, the application is telling someone a drug is fine when the
    guideline says otherwise.
    """
    offenders = []
    for row in rows:
        guidance = classify(row["Recommendation"])
        # "No need to avoid" is the opposite of avoidance. Advice to avoid other
        # medicines may sit under this label only because the label says so too.
        lowered = guidance.text.lower().replace("no need to avoid", "")
        if guidance.caution:
            lowered = lowered.replace(guidance.caution.lower(), "")
        if guidance.action is Action.STANDARD and any(
            phrase in lowered
            for phrase in ("avoid", "contraindicat", "is not recommended", "should not")
        ):
            offenders.append((row["Drug"], row["Phenotype1"], guidance.text[:90]))
    assert not offenders, f"reassuring label over avoidance text: {offenders}"


def test_advice_to_avoid_other_medicines_is_never_dropped(rows):
    """Tamoxifen: standard dosing, but CPIC says which medicines to avoid with it."""
    for phenotype in ("Ultrarapid Metabolizer", "Normal Metabolizer", "Intermediate Metabolizer"):
        guidance = classify(find(rows, "tamoxifen", phenotype))
        assert guidance.caution.startswith("Avoid") and "CYP2D6" in guidance.caution
    assert {r["Drug"] for r in rows if classify(r["Recommendation"]).caution} == {"tamoxifen"}


def test_a_real_avoid_survives_the_exceptions():
    """An exception blanks its own words only, never an "avoid" beside it."""
    for text in (
        "There is no need to avoid X. Avoid tamoxifen use.",
        "Avoid moderate and strong CYP2D6 inhibitors. Avoid tamoxifen use.",
        "If aromatase inhibitor use is contraindicated, tamoxifen is contraindicated.",
        "Avoid CYP2D6 substrates.",
    ):
        assert classify(text).action is Action.AVOID, text


def test_empty_text_is_not_reassuring():
    """Absent guidance must never be reported as safe."""
    for value in ("", None, "None", "nan", "  "):
        assert classify(value).action is Action.NONE


def test_unmatched_text_falls_to_none_not_standard():
    """Text matching no rule is unclassified, never defaulted to reassuring."""
    guidance = classify("Some sentence with no recognised clinical phrasing.")
    assert guidance.action is Action.NONE
    assert guidance.text  # the original text is still preserved for display


def test_avoid_wins_over_later_mitigation():
    """'Avoid X; if X is warranted, monitor' is AVOID, not ADJUST."""
    text = (
        "Avoid amitriptyline use; If amitriptyline is warranted, utilize "
        "therapeutic drug monitoring to guide dose adjustments."
    )
    assert classify(text).action is Action.AVOID


def test_generic_disease_guidance_is_not_a_dose_adjustment():
    """The statin phrasing must classify on its leading clause.

    'Prescribe desired starting dose and adjust doses based on
    disease-specific guidelines' is standard dosing plus ordinary clinical
    practice, not a pharmacogenomic dose change.
    """
    text = (
        "Prescribe desired starting dose and adjust doses of atorvastatin "
        "based on disease-specific guidelines."
    )
    assert classify(text).action is Action.STANDARD


def test_real_dose_adjustments_still_detected():
    for text in (
        "Start with reduced starting doses (30%-80% of normal dose).",
        "Increase starting dose 1.5 to 2 times recommended starting dose.",
        "Consider initiating efavirenz with decreased dose of 400 mg/day.",
        "Increase starting daily dose by 100%. Monitor for efficacy.",
    ):
        assert classify(text).action is Action.ADJUST, text


def test_classification_is_auditable(rows):
    """Every non-NONE classification records the phrase that caused it."""
    for row in rows:
        guidance = classify(row["Recommendation"])
        if guidance.action is not Action.NONE:
            assert guidance.matched_phrase, guidance.text[:80]
            assert guidance.matched_phrase.lower() in guidance.text.lower()


def test_classify_all_takes_most_restrictive():
    result = classify_all(
        [
            "Prescribe desired starting dose.",
            "Avoid this drug.",
            "Consider an alternative agent.",
        ]
    )
    assert result.action is Action.AVOID


def test_classify_all_empty_is_none():
    assert classify_all([]).action is Action.NONE


# -- coverage ------------------------------------------------------------


def test_most_rows_classify(rows):
    """Guards against a rule change silently degrading coverage."""
    unclassified = [
        row
        for row in rows
        if classify(row["Recommendation"]).action is Action.NONE
        and classify(row["Recommendation"]).text
    ]
    ratio = len(unclassified) / len(rows)
    assert ratio < 0.06, f"{ratio:.1%} of rows unclassified ({len(unclassified)})"


def test_severity_ordering_is_strict():
    order = [Action.NONE, Action.STANDARD, Action.ADJUST, Action.ALTERNATIVE, Action.AVOID]
    severities = [a.severity for a in order]
    assert severities == sorted(severities)
    assert len(set(severities)) == len(severities)


def test_every_action_has_label_and_detail():
    for action in Action:
        assert action.label and action.detail
        # No action's wording may read as a directive to the patient.
        assert "take it" not in action.label.lower()
        assert "leave it" not in action.label.lower()

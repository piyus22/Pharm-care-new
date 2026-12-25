"""Classify a CPIC recommendation into an action category.

Design constraint, and the reason this module exists at all:

    The category is derived from the text CPIC wrote for that exact
    gene/phenotype pair. It is never derived from the phenotype itself.

v1 inferred actionability from the phenotype name:

    if phenotype.startswith("Normal Metabolizer") or phenotype.startswith("Rapid Metabolizer"):
        "Take it!"

and was therefore wrong wherever a normal metaboliser still warrants
avoidance -- amitriptyline, nortriptyline, doxepin, imipramine,
clomipramine, trimipramine, tamoxifen, the thiopurines -- and wrong again
for every non-metabolizer phenotype class, which all fell through to
"Leave it!" including plain ``Normal Function``.

Classifying CPIC's own sentence instead makes the output a *summary of the
source*, which is checkable, rather than an independent clinical judgment,
which would not be. Every classification records the phrase that triggered
it so a reader can audit it against the verbatim text shown beside it.

Rule order matters: rules are evaluated most-restrictive first, so a
recommendation that says "avoid X; if X is warranted, monitor levels"
classifies as AVOID rather than MONITOR.

"Avoid" is not always about the drug in question. Three phrasings in the CPIC
table use it, or "contraindicated", about something else (``_NOT_THIS_DRUG``):
atazanavir's "no need to avoid", and tamoxifen's advice on CYP2D6 inhibitors
and on patients who cannot take an aromatase inhibitor. They do not select
AVOID, but advice to avoid *other* medicines is kept as ``caution`` and shown
with the label, so the label never reads as plain reassurance.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum


class Action(StrEnum):
    """What CPIC's recommendation tells a prescriber to do."""

    AVOID = "avoid"
    ALTERNATIVE = "alternative"
    ADJUST = "adjust"
    STANDARD = "standard"
    NONE = "none"

    @property
    def label(self) -> str:
        return {
            Action.AVOID: "Avoid",
            Action.ALTERNATIVE: "Consider an alternative",
            Action.ADJUST: "Adjust dose or monitor",
            Action.STANDARD: "Standard dosing",
            Action.NONE: "No recommendation",
        }[self]

    @property
    def detail(self) -> str:
        """One line explaining what the category means."""
        return {
            Action.AVOID: (
                "CPIC's guidance for this phenotype advises against using "
                "this drug."
            ),
            Action.ALTERNATIVE: (
                "CPIC's guidance suggests considering a different drug for "
                "this phenotype."
            ),
            Action.ADJUST: (
                "CPIC's guidance recommends a dose change or additional "
                "monitoring rather than a different drug."
            ),
            Action.STANDARD: (
                "CPIC's guidance indicates normal, label-recommended dosing "
                "for this phenotype."
            ),
            Action.NONE: (
                "CPIC does not provide a recommendation for this phenotype. "
                "This is not the same as the drug being safe."
            ),
        }[self]

    @property
    def severity(self) -> int:
        """Ordering for display emphasis; higher means more restrictive."""
        return {
            Action.AVOID: 4,
            Action.ALTERNATIVE: 3,
            Action.ADJUST: 2,
            Action.STANDARD: 1,
            Action.NONE: 0,
        }[self]


@dataclass(frozen=True)
class Guidance:
    """A classified recommendation, with the evidence for the classification."""

    action: Action
    #: The exact phrase in the CPIC text that selected this category.
    matched_phrase: str
    #: CPIC's recommendation, unmodified. Always displayed.
    text: str
    #: CPIC's advice, in its own words, to avoid *other* medicines alongside
    #: this one. Shown with the label wherever the label is not AVOID.
    caution: str = ""

    @property
    def is_auditable(self) -> bool:
        return bool(self.matched_phrase)

    @property
    def conclusion(self) -> str:
        """The headline of a result: what to do, with CPIC's own amount."""
        return _conclude(self)[0]

    @property
    def condition(self) -> str:
        """What the headline depends on, or an empty string."""
        return _conclude(self)[1]

    @property
    def is_usual(self) -> bool:
        """True for the usual dose with nothing attached to it."""
        return (
            self.action is Action.STANDARD
            and self.conclusion == USUAL
            and self.condition != _GENE_UNKNOWN
        )


# Avoidance language that is not about the drug itself. Literal on purpose: a
# looser pattern here could hide a real "avoid".
_OTHER_MEDICINES = re.compile(
    r"\bavoid\s+(?:moderate\s+and\s+strong\s+CYP2D6|CYP2D6\s+strong\s+to\s+weak)\s+inhibitors",
    re.IGNORECASE,
)
_NOT_THIS_DRUG = re.compile(
    r"\bno\s+need\s+to\s+avoid|"
    r"\bif\s+aromatase\s+inhibitor\s+use\s+is\s+contraindicated|" + _OTHER_MEDICINES.pattern,
    re.IGNORECASE,
)

# Ordered most-restrictive first. Each entry is (Action, compiled pattern).
# Patterns are deliberately literal and narrow: a rule that is easy to read
# is a rule a reviewer can check against the guideline.
_RULES: list[tuple[Action, re.Pattern[str]]] = [
    (
        Action.AVOID,
        re.compile(
            r"\b(avoid\s+(?:the\s+)?(?:use\s+of\s+)?[\w-]+|"
            r"is\s+contraindicated|contraindicated\b|"
            r"should\s+not\s+be\s+(?:used|administered|prescribed)|"
            r"is\s+not\s+recommended|are\s+not\s+recommended|"
            r"do\s+not\s+(?:use|administer|prescribe))",
            re.IGNORECASE,
        ),
    ),
    (
        Action.ALTERNATIVE,
        re.compile(
            r"\b((?:consider|choose|select|use|recommend|prescribe|utilize)"
            r"\s+(?:an?\s+)?(?:different|alternative)|"
            r"consider\s+hormonal\s+therapy\s+such\s+as|"
            r"alternative\s+(?:drug|agent|therapy|statin|hormonal)\b|"
            r"switch\s+to\s+(?:an?\s+)?(?:different|alternative))",
            re.IGNORECASE,
        ),
    ),
    (
        Action.ADJUST,
        re.compile(
            r"\b(reduce\s+(?:the\s+)?(?:starting\s+)?dose|"
            r"reduced\s+(?:starting\s+|daily\s+)?doses?|"
            r"reduction\s+in\s+(?:the\s+)?(?:daily\s+|starting\s+)?dose|"
            r"dose\s+reduction|"
            r"(?:increase|increasing|decrease|decreasing|lower|lowering)"
            r"\s+(?:the\s+)?(?:starting\s+|daily\s+|initial\s+)*dose|"
            r"increase\s+starting\s+daily\s+dose|"
            r"(?:decreased|increased)\s+dose\b|"
            r"start\s+with\s+(?:a\s+)?reduced|"
            r"titrat\w+|"
            r"therapeutic\s+drug\s+monitoring|"
            # "adjust doses based on disease-specific guidelines" is generic
            # clinical practice appended to a standard-dosing recommendation
            # (all the statins read this way), not a pharmacogenomic dose
            # change. Excluded so those classify as STANDARD, which is what
            # the leading clause -- "Prescribe desired starting dose" --
            # actually says.
            # The \b after doses? is load-bearing: without it the engine
            # backtracks to match "dose" inside "doses", the lookahead then
            # inspects "s based on..." and spuriously succeeds.
            r"adjust\s+(?:the\s+)?doses?\b(?!(?:\s+of\s+[\w-]+)?\s+based\s+on\s+"
            r"(?:disease|specific|the\s+disease))"
            # Mercaptopurine and thioguanine with both genes normal: "start with
            # normal starting dose and adjust doses ... without any special
            # emphasis" is ordinary practice too. When a gene is unknown the
            # same sentence is followed by "monitor closely", which must stay.
            r"(?![^.]*without\s+any\s+special\s+emphasis(?!.*monitor\s+closely))|"
            # A capped starting dose: "Prescribe <=40mg as a starting dose".
            r"prescribe\s*<=\s*\d+\s*mg|"
            r"monitor\s+for\s+(?:efficacy|toxicity|adverse|response|clinical)|"
            r"initiate\s+with\s+a\s+dose\s+of|"
            r"consider\s+a\s+\d+%|"
            r"\d+%\s+(?:of\s+)?(?:the\s+)?(?:normal|standard|recommended|reduction))",
            re.IGNORECASE,
        ),
    ),
    (
        Action.STANDARD,
        re.compile(
            r"\b(prescribe\s+desired\s+starting\s+dose|"
            r"(?:use|initiate)\s+[\w-]+\s+according\s+to\s+the\s+product\s+label|"
            r"according\s+to\s+the\s+product\s+label|"
            r"label[\s-]recommended\s+(?:age|dosing|dose|dosage)|"
            r"use\s+.{0,40}\blabel[\s-]recommended|"
            r"no\s+indication\s+to\s+change\s+dose|"
            r"(?:standard|recommended)\s+(?:starting\s+)?(?:daily\s+)?dos(?:e|ing)\b|"
            r"no\s+need\s+to\s+avoid|"
            r"standard\s+of\s+care\s+dosing|"
            r"normal\s+(?:starting\s+)?dose)",
            re.IGNORECASE,
        ),
    ),
]

#: The headline for standard dosing with nothing attached.
USUAL = "Usual dose"

# Headlines, first match wins. Each one is a short form of the phrase it
# matches, and every number in it is copied out of CPIC's sentence, never
# worked out here. A sentence that matches nothing keeps the plain wording of
# its category in ``_PLAIN``, so new CPIC text can never gain an invented dose.
_AMOUNTS: dict[Action, list[tuple[str, str]]] = {
    Action.AVOID: [
        (r"avoid\s+standard\s+dose", "Avoid the usual dose"),
    ],
    Action.ALTERNATIVE: [
        (r"^(?:based on \w+(?: status)?, )?prescribe\s*<=\s*(\d+)\s*mg", "Start at {0} mg or less"),
        (r"^consider a ([\d-]+)% reduction", "Consider starting {0}% lower, or another medicine"),
        (
            r"^select alternative.*consider a ([\d-]+)% reduction",
            "Choose another medicine, or start {0}% lower",
        ),
        (
            r"reduce starting doses to (\d+)% of normal dose",
            "Another medicine, or start at {0}% of the usual dose",
        ),
        (
            r"reduce daily dose by (\d+)-fold",
            "Another medicine, or a dose {0} times lower",
        ),
        (r"^(?:choose|select|prescribe|recommend) (?:an )?alternative", "Choose another medicine"),
    ],
    Action.ADJUST: [
        (
            r"^initiate standard starting daily dose\. consider increasing",
            "Usual dose, higher for some uses",
        ),
        (r"^initiate standard starting daily dose\. for chronic.*consider 50% reduction", "Usual dose, then maybe half"),
        (r"^initiate therapy with standard recommended dose", "Usual dose, with blood level checks"),
        (r"start with normal starting dose.*monitor closely", "Usual dose, with close monitoring"),
        (r"^consider a ([\d-]+)% reduction", "Consider starting {0}% lower"),
        (r"^reduce starting dose by ([\d-]+)%", "Start {0}% lower"),
        (r"^increase starting daily dose by 100%", "Start at double the usual dose"),
        (
            r"^increase starting dose ([\d.]+ to [\d.]+) times",
            "Start at {0} times the usual dose",
        ),
        (
            r"with ([\d-]+)% of the lowest recommended starting dose",
            "Start at {0}% of the lowest dose",
        ),
        (
            r"reduced (?:starting )?doses \((\d+%?(?:-| to )\d+)% of normal dose\)",
            "Start at {0}% of the usual dose",
        ),
        (r"prescribe\s*<=\s*(\d+)\s*mg", "Start at {0} mg or less"),
        (r"decreased dose of ([\d]+(?: or \d+)?) mg/day", "Consider {0} mg a day"),
        (r"^initiate with a dose of (\d+) mg/day", "Start at {0} mg a day"),
    ],
    Action.STANDARD: [
        (r"monitor closely", "Usual dose, with close monitoring"),
        (r"increased risk for myopathy", "Usual dose, with a muscle risk to watch"),
    ],
}
_PLAIN = {
    Action.AVOID: "Avoid this medicine",
    Action.ALTERNATIVE: "Consider another medicine",
    Action.ADJUST: "Adjust the dose or monitor",
    Action.STANDARD: USUAL,
    Action.NONE: "No recommendation",
}

# The line under the headline: a limit or a condition CPIC attaches to it.
_GENE_UNKNOWN = "One gene is unknown."
_CONDITIONS: list[tuple[str, str]] = [
    (
        r"(?:needed for desired efficacy, consider|or) an alternative statin",
        "If that is not enough, CPIC suggests another statin.",
    ),
    (r"non-malignant conditions, consider alternative", "Which one depends on the condition treated."),
    (
        r"genotype (?:result )?is not available|could not be (?:assigned|determined)",
        _GENE_UNKNOWN,
    ),
    (r"use prasugrel or ticagrelor", "CPIC names prasugrel or ticagrelor instead."),
    (r"should not exceed ([\d.]+) mg/kg/day", "No more than {0} mg/kg a day, with blood level checks."),
    (r">12 weeks\) and efficacy achieved", "Halving is for use beyond 12 weeks, once it works."),
    (r"for the treatment of h\. pylori", "Higher for H. pylori infection or erosive esophagitis."),
    (
        r"^avoid .*warranted, consider a ([\d-]+)% reduction",
        "If there is no other choice, CPIC says to start {0}% lower.",
    ),
    (r"^avoid .*consider alternative drug", "CPIC says to consider another medicine."),
    (r"consider an? (?:non-\w+ )opioid", "Another opioid may suit you better."),
    (r"reduced (?:starting )?doses \(.*if normal starting dose is", "Only if the usual dose is a full one."),
    (r"^initiate with a dose of", "CPIC then raises it step by step."),
    (r"^(?:consider a|increase starting).*therapeutic drug monitoring", "Blood level checks then set the dose."),
]


def _conclude(guidance: Guidance) -> tuple[str, str]:
    """Headline and condition for a classified sentence. See ``_AMOUNTS``."""
    text = " ".join(guidance.text.split())
    if guidance.action is Action.NONE:
        return _PLAIN[Action.NONE], "That does not mean the medicine is safe."

    def first(rules: list[tuple[str, str]]) -> str:
        for pattern, words in rules:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return words.format(*(re.sub(r"%?(?:-| to )", " to ", g) for g in match.groups()))
        return ""

    headline = first(_AMOUNTS[guidance.action]) or _PLAIN[guidance.action]
    condition = first(_CONDITIONS)
    if guidance.caution and guidance.action is Action.STANDARD:
        headline += ", with medicines to avoid"
    elif guidance.caution:
        condition = f"{condition} CPIC also names medicines to avoid with it.".strip()
    return headline, condition


_NULLISH = {"", "none", "nan", "n/a", "na", "-"}


def classify(text: str | None) -> Guidance:
    """Classify a CPIC recommendation string.

    Returns :data:`Action.NONE` when CPIC provides no text -- explicitly
    *not* a signal that the drug is safe, which is why the label reads
    "No recommendation" rather than anything reassuring.
    """
    cleaned = (text or "").strip()
    if cleaned.lower() in _NULLISH:
        return Guidance(action=Action.NONE, matched_phrase="", text="")

    # Blanked to the same length, so a match still lines up with the original.
    about_drug = _NOT_THIS_DRUG.sub(lambda m: " " * len(m.group(0)), cleaned)
    other = _OTHER_MEDICINES.search(cleaned)

    for action, pattern in _RULES:
        match = pattern.search(about_drug if action is Action.AVOID else cleaned)
        if match:
            return Guidance(
                action=action,
                matched_phrase=match.group(0).strip(),
                text=cleaned,
                caution=other.group(0) if other and action is not Action.AVOID else "",
            )

    # Text exists but matches no rule. Report it as unclassified rather than
    # defaulting to anything reassuring -- defaulting to "standard" here is
    # exactly the failure mode that made v1 dangerous.
    return Guidance(action=Action.NONE, matched_phrase="", text=cleaned)


def classify_all(texts: list[str]) -> Guidance:
    """Classify several recommendation strings, keeping the most restrictive.

    Some drug/phenotype pairs carry more than one recommendation row. Taking
    the most restrictive is the only safe reduction. v1 used
    ``drop_duplicates(keep='first')``, i.e. whichever row happened to sort
    first.
    """
    if not texts:
        return Guidance(action=Action.NONE, matched_phrase="", text="")
    results = [classify(t) for t in texts]
    return max(results, key=lambda g: g.action.severity)

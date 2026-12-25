"""Everyday facts about the medicines, kept apart from the clinical data.

Nothing here can influence a result. :mod:`app.pgx.catalog` decides which
medicines exist and what CPIC says about them. This module only adds:

* brand names, so that typing "Plavix" finds clopidogrel;
* one short use per common medicine, for the picture on the home page;
* plain-language wording of CPIC's sentences, drafted ahead of time by AI.

The plain wording is looked up by CPIC's *exact* text. If CPIC changes a
sentence, its explanation disappears until someone writes a new one, so an old
explanation can never sit under new advice. It is always shown below CPIC's
own words, labelled as AI, and never chooses the label (invariant I23).
"""

from __future__ import annotations

import functools
import json
from dataclasses import dataclass

from .catalog import DATA_DIR


@dataclass(frozen=True)
class Medicine:
    name: str
    brands: tuple[str, ...] = ()
    use: str = ""
    common: bool = False


@functools.lru_cache(maxsize=1)
def _medicines() -> dict[str, Medicine]:
    rows = json.loads((DATA_DIR / "medicines.json").read_text(encoding="utf-8"))
    return {
        row["name"]: Medicine(
            name=row["name"],
            brands=tuple(row.get("brands", ())),
            use=row.get("use", ""),
            common=row.get("common", False),
        )
        for row in rows
    }


def with_use() -> list[Medicine]:
    """Medicines that carry a one-line use, for the home page."""
    return [m for m in _medicines().values() if m.use]


def common() -> list[Medicine]:
    """Medicines shown before a visitor searches or asks for all of them."""
    return [m for m in _medicines().values() if m.common]


def search_text(name: str) -> str:
    """Lower-case names a visitor might type for ``name``, joined by ``|``."""
    known = _medicines().get(name)
    return "|".join([name, *(known.brands if known else ())]).lower()


@functools.lru_cache(maxsize=1)
def plain_words() -> dict[str, str]:
    """CPIC's exact sentence to its plain-language wording."""
    rows = json.loads((DATA_DIR / "plain_words.json").read_text(encoding="utf-8"))
    return {row["cpic"]: row["plain"] for row in rows}

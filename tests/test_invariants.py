"""Machine-guarded invariants.

`DEVLOG.md` lists behaviours that were wrong once and are now fixed. Several
were reintroduced after being fixed, so the list is only useful if something
checks it. These tests make two of them enforceable that were previously
"check by eye in review", and make the DEVLOG itself self-verifying: an
invariant recorded without a real guarding test fails CI.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
TESTS = ROOT / "tests"
DEVLOG = ROOT / "DEVLOG.md"


def _python_files() -> list[Path]:
    return sorted(APP.rglob("*.py"))


# -- I12 / I13: no process-global or shell escapes --------------------------


@pytest.mark.parametrize("attr", ["chdir", "system"])
def test_no_os_chdir_or_os_system_calls(attr):
    """Invariants I12 and I13.

    v1 called ``os.chdir(id)`` inside its request handler, mutating state for
    the whole process -- concurrent jobs read each other's results, and an
    exception between the two chdir calls stranded the worker permanently.
    It also built shell commands from user-supplied filenames with
    ``os.system``, including ``rm -r /uploads/*.tbi`` against the filesystem
    root.

    Both names still appear in module docstrings, which is deliberate: they
    document what was replaced. So this parses the AST and looks for real
    calls rather than grepping, which would flag the prose.
    """
    offenders = []
    for path in _python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr != attr:
                continue
            target = node.func.value
            if isinstance(target, ast.Name) and target.id == "os":
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")

    assert not offenders, (
        f"os.{attr}() is called at {offenders}. See DEVLOG.md invariants "
        f"I12/I13 before changing this."
    )


def test_subprocess_calls_never_use_shell():
    """Shell interpretation must stay off, even with argument lists."""
    offenders = []
    for path in _python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg == "shell":
                    is_true = (
                        isinstance(keyword.value, ast.Constant)
                        and keyword.value.value is True
                    )
                    if is_true:
                        offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, f"shell=True found at {offenders}"


# -- the DEVLOG must stay honest -------------------------------------------


def _collect_test_names() -> set[str]:
    names: set[str] = set()
    for path in TESTS.rglob("test_*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                names.add(node.name)
    return names


@pytest.mark.skipif(not DEVLOG.exists(), reason="DEVLOG.md not present")
def test_every_devlog_invariant_names_a_real_test():
    """An invariant without a guarding test is just a comment.

    Parses the invariant table in DEVLOG.md and asserts that every
    ``test_*`` name in the "Guarded by" column actually exists. This is what
    keeps the invariant list from drifting away from the suite as the code
    changes.
    """
    known = _collect_test_names()
    rows = [
        line
        for line in DEVLOG.read_text(encoding="utf-8").splitlines()
        if re.match(r"^\|\s*I\d+\s*\|", line)
    ]
    assert rows, "no invariant rows found in DEVLOG.md -- has the table moved?"

    missing: list[str] = []
    unguarded: list[str] = []
    for row in rows:
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        ident, guard = cells[0], cells[-1]
        referenced = re.findall(r"test_[a-z0-9_]+", guard)
        if not referenced:
            # Allowed only if the row points at a concrete code location.
            if "::" not in guard:
                unguarded.append(ident)
            continue
        for name in referenced:
            if name not in known:
                missing.append(f"{ident} -> {name}")

    assert not missing, f"DEVLOG invariants name tests that do not exist: {missing}"
    assert not unguarded, (
        f"DEVLOG invariants with no guarding test or code reference: {unguarded}"
    )


@pytest.mark.skipif(not DEVLOG.exists(), reason="DEVLOG.md not present")
def test_devlog_documents_the_reintroduced_regression():
    """Trap T1 must stay documented.

    It is the one defect that was fixed, reintroduced by a later change, and
    fixed again. Losing that note is how it happens a third time.
    """
    text = DEVLOG.read_text(encoding="utf-8")
    assert "T1" in text
    assert "all_genes_called" in text, (
        "DEVLOG no longer names the guard that prevents an uncalled gene "
        "being reported as a resolved, reassuring result."
    )


# -- I16: the privacy page promises no outbound requests -------------------

WEB = APP / "web"
#: Anything that would make the browser fetch from another origin.
_REMOTE_URL = re.compile(
    r"""(?:src|href|@import\s+url\(|url\(\s*)["']?\s*(https?:)?//([A-Za-z0-9.\-]+)""",
    re.IGNORECASE,
)
#: Links the user clicks are fine; only *fetched* subresources break the claim.
_FETCHING_ATTR = re.compile(
    r"""<(?:script|link|img|iframe|source|video|audio|embed|object)\b[^>]*?"""
    r"""\b(?:src|href|data)\s*=\s*["']\s*(https?:)?//""",
    re.IGNORECASE,
)


def _strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)


def _strip_html_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def test_no_externally_fetched_subresources():
    """Invariant I16.

    ``/privacy`` tells the user: "No analytics, no trackers, no external
    fonts, scripts or images. The page makes no outbound requests." That is a
    promise about someone's genomic data, so it needs a guard rather than
    good intentions.

    Comments are stripped before matching. The stylesheet header documents
    that it deliberately avoids ``fonts.googleapis.com``, and a naive grep
    flags that sentence as a violation -- the same false positive the
    ``os.chdir`` docstrings produce for I12.

    Ordinary <a href> links to CPIC and PyPGx are fine: the user chooses to
    follow them, and nothing is fetched while the page renders.
    """
    offenders = []

    for path in sorted((WEB / "templates").rglob("*.html")):
        body = _strip_html_comments(path.read_text(encoding="utf-8"))
        for m in _FETCHING_ATTR.finditer(body):
            offenders.append(f"{path.relative_to(ROOT)}: {m.group(0)[:70]}")

    for path in sorted((WEB / "static").rglob("*.css")):
        body = _strip_css_comments(path.read_text(encoding="utf-8"))
        if "@import" in body:
            offenders.append(f"{path.relative_to(ROOT)}: @import")
        for m in _REMOTE_URL.finditer(body):
            offenders.append(f"{path.relative_to(ROOT)}: url({m.group(2)})")

    assert not offenders, (
        "These would make the page fetch from another origin, contradicting "
        f"the privacy page: {offenders}"
    )


def test_hero_artwork_is_local_and_original():
    """No bundled raster stock imagery.

    v1's hero was a watermarked Shutterstock comp
    (``shutterstock.com · 1226220355``), invisible only because
    ``background-size: cover`` cropped the watermark off. Shipping it in a
    public repository is infringement. The pack of pills on the home page is
    drawn in code instead, by ``pack.js``.
    """
    rasters = [
        p.relative_to(ROOT).as_posix()
        for p in (WEB / "static").rglob("*")
        if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".gif", ".webp"}
    ]
    assert not rasters, f"unexpected raster images in static/: {rasters}"
    pack = (WEB / "static" / "pack.js").read_text(encoding="utf-8")
    assert "TextureLoader" not in pack and "ImageLoader" not in pack, "the picture loads an image"


def test_cloudflare_publishes_the_folder_the_build_writes():
    """Cloudflare runs only `npx wrangler deploy`, so this file has to be right."""
    config = (ROOT / "wrangler.jsonc").read_text()
    assert '"directory": "dist/pharmcare-site"' in config
    assert '"dist" / "pharmcare-site"' in (ROOT / "cloudflare" / "build.py").read_text()
    assert "bash cloudflare/build.sh" in config
    assert (ROOT / "cloudflare" / "build.sh").exists()

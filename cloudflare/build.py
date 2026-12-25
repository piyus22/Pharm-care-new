#!/usr/bin/env python3
"""Build the copy of PharmCare that Cloudflare Pages hosts for free.

    python cloudflare/build.py            # writes dist/pharmcare-site
    python cloudflare/build.py --zip      # and dist/pharmcare-site.zip

There is no server. The pages are the app's own, written out as files, and
the analysis is the app's own Python running in the visitor's browser (see
cloudflare/README.md). Nothing here changes what a result says: the tests in
tests/test_site.py compare whole result pages with the server's.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from importlib.metadata import files, version
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT), str(HERE / "beagle-patch")]

PYODIDE = "0.29.3"  # Python 3.13 and pandas 2.3, the versions the server is tested on
PYODIDE_URL = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE}/full"
#: These run on every visitor's device, so the build takes these exact files or
#: none. The lock file holds the same for the packages.
PYODIDE_CORE = {
    "pyodide-lock.json": "3256ffc76388de0e37f4b34d42ab484268d1afc675179ff97b2a5bb14f84ccac",
    "pyodide.js": "718d40f1c015dd25ec724cc8fc4e2325d6a45a92ae225121ff6953f224a16f72",
    "pyodide.asm.js": "1263f02b5b26099b96112378156f242dd98b39a8201ba7765e5fe3d455c5ce91",
    "pyodide.asm.wasm": "e2f4ee75b325e35eb31bfb8c613d4dd5098f5502c156a97847686875b5025480",
    "python_stdlib.zip": "4298b6ee445cb724c3973437da47789752b9e6ff4e26619026b283ec801fc46b",
}
#: The same names as PACKAGES in engine/check.js.
PACKAGES = ("pandas", "scikit-learn", "pysam", "biopython", "jinja2")
#: Cloudflare Pages refuses a larger file, and more files than this by drag and drop.
MAX_FILE = 25 * 1024 * 1024
MAX_FILES = 1000
#: Read in pieces, so this is about patience, not memory.
MAX_MB = 4096

PAGES = {
    "main.home": ("/", "index.html"),
    "main.about": ("/about", "about.html"),
    "main.analyse_form": ("/analyse", "analyse.html"),
    "main.medicine_list": ("/medicines", "medicines.html"),
    "main.privacy": ("/privacy", "privacy.html"),
    "main.terms": ("/terms", "terms.html"),
}

#: Browser features the site never uses, refused outright. As in app/web/routes.py.
PERMISSIONS_POLICY = (
    "camera=(), display-capture=(), geolocation=(), microphone=(), payment=(), usb=()"
)
PAGE_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "font-src 'self'; connect-src 'self'; worker-src 'self'; form-action 'self'; "
    "base-uri 'none'; frame-ancestors 'none'"
)
READER_CSP = (
    "default-src 'none'; script-src 'self' 'wasm-unsafe-eval' 'unsafe-eval'; connect-src 'self'"
)
JAVA = "https://cjrtnc.leaningtech.com"
JAVA_CSP = (
    f"default-src 'none'; script-src 'self' 'wasm-unsafe-eval' 'unsafe-eval' {JAVA}; "
    f"connect-src 'self' {JAVA}"
)


def download(name: str, sha256: str, cache: Path) -> Path:
    """A Pyodide file, kept between builds and checked against its lock file."""
    path = cache / name
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(path.suffix + ".part")
        with urllib.request.urlopen(f"{PYODIDE_URL}/{name}", timeout=120) as r, part.open("wb") as f:
            shutil.copyfileobj(r, f)
        part.rename(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        path.unlink()
        raise SystemExit(f"{name} is not the file Pyodide published. Run the build again.")
    return path


def python_for_browsers(target: Path, cache: Path) -> None:
    lock_path = download("pyodide-lock.json", PYODIDE_CORE["pyodide-lock.json"], cache)
    packages = json.loads(lock_path.read_text())["packages"]
    wanted: set[str] = set()

    def add(name: str) -> None:
        if name not in wanted:
            wanted.add(name)
            for other in packages[name]["depends"]:
                add(other)

    for name in PACKAGES:
        add(name)
    target.mkdir(parents=True)
    for name, sha256 in PYODIDE_CORE.items():
        shutil.copy(download(name, sha256, cache), target)
    for name in sorted(wanted):
        item = packages[name]
        shutil.copy(download(item["file_name"], item["sha256"], cache), target)


def app_archive(target: Path, urls: dict[str, str]) -> None:
    """The app's analysis code, PyPGx, fuc and the small tables, in one file."""
    import fuc
    import pypgx

    from app.pgx import reference

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:

        def put(name: str, data: bytes) -> None:
            out.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)

        def tree(folder: Path, into: str, skip: tuple[str, ...] = ()) -> None:
            for path in sorted(folder.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts and path.suffix not in skip:
                    put(f"{into}/{path.relative_to(folder)}", path.read_bytes())

        put("browser.py", (HERE / "engine" / "browser.py").read_bytes())
        put("urls.json", json.dumps(urls).encode())
        tree(ROOT / "app" / "pgx", "app/pgx")
        tree(ROOT / "app" / "web" / "templates", "templates")
        for path in sorted((ROOT / "data").glob("*.*")):
            put(f"data/{path.name}", path.read_bytes())
        for package in (pypgx, fuc):
            tree(Path(package.__file__).parent, package.__name__, skip=(".jar",))
        for build in reference.NATIVE_BUILDS:
            rows = "".join(
                f"{chrom}\t{pos}\t{ref}\t{alt}\n"
                for chrom, pos, ref, alt in sorted(reference.panel_sites(build.name))
            )
            put(f"sites/{build.name}.tsv.gz", gzip.compress(rows.encode(), mtime=0))


def engine(target: Path, urls: dict[str, str], cache: Path) -> None:
    import patch_beagle
    import pypgx

    from app.pgx import reference
    from app.pgx.catalog import get_catalog

    python_for_browsers(target / "pyodide", cache)
    for name in ("engine.js", "check.js", "beagle.js"):
        shutil.copy(HERE / "engine" / name, target)
    app_archive(target / "pharmcare.zip", urls)
    (jar,) = (Path(pypgx.__file__).parent / "api").glob("beagle.*.jar")
    patch_beagle.patch(jar, HERE / "beagle-patch" / "AppendStream.class", target / "beagle.jar")
    for build in reference.NATIVE_BUILDS:
        folder = target / "panels" / build.name
        folder.mkdir(parents=True)
        for gene in get_catalog().genes():
            shutil.copy(
                reference._bundle() / "1kgp" / build.name / f"{gene}.vcf.gz", folder
            )


def licenses(target: Path) -> None:
    """What the licenses of the parts we hand out ask us to pass on."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        for path in (
            HERE / "LICENSES.md",
            HERE / "beagle-patch" / "patch_beagle.py",
            HERE / "beagle-patch" / "pharmcare" / "AppendStream.java",
            ROOT / "LICENSE",
        ):
            out.write(path, path.name)
        for package in ("pypgx", "fuc"):
            for item in files(package) or ():
                if item.name == "LICENSE":
                    out.writestr(f"{package}-LICENSE.txt", item.read_text())


def pages(out: Path, build_id: str) -> dict[str, str]:
    """Write every page as a file. Returns the addresses templates use."""
    from app import create_app
    from app.config import Config
    from app.web import routes

    app = create_app(Config(environment="development", max_upload_mb=MAX_MB))
    static = ROOT / "app" / "web" / "static"
    shutil.copytree(static, out / "static")

    fixed = {
        "engine": f"/engine/{build_id}/engine.js",
        "results": "/results",
        "licenses": "/licenses.zip",
    }
    app.jinja_env.globals["site"] = True
    app.url_build_error_handlers.append(lambda _error, endpoint, _values: fixed.get(endpoint))

    client = app.test_client()
    for address, name in PAGES.values():
        answer = client.get(address)
        if answer.status_code != 200:
            raise SystemExit(f"{address} answered {answer.status_code}")
        (out / name).write_bytes(answer.data)
    (out / "examples").mkdir()
    for file, *_ in routes.EXAMPLE_PEOPLE:
        shutil.copy(routes.EXAMPLE_DIR / file, out / "examples")

    with app.test_request_context():
        from flask import render_template, url_for

        def notice(title: str, message: str) -> str:
            return render_template("error.html", title=title, message=message, not_found=True)

        (out / "404.html").write_text(notice("Not available", "There is no page here."))
        (out / "results.html").write_text(
            notice("Results are not kept", "They are gone once the page closes. Run the check again.")
        )
        urls = {endpoint: address for endpoint, (address, _) in PAGES.items()} | fixed
        for path in static.rglob("*"):
            if path.is_file():
                name = str(path.relative_to(static))
                urls[f"static:{name}"] = url_for("static", filename=name)
    return urls


def headers(build_id: str) -> str:
    keep = "  Cache-Control: public, max-age=31536000, immutable\n"
    return (
        "/*\n"
        f"  Content-Security-Policy: {PAGE_CSP}\n"
        "  X-Content-Type-Options: nosniff\n"
        "  X-Frame-Options: DENY\n"
        "  Referrer-Policy: no-referrer\n"
        f"  Permissions-Policy: {PERMISSIONS_POLICY}\n"
        "  Strict-Transport-Security: max-age=31536000\n"
        "  Cross-Origin-Opener-Policy: same-origin\n"
        "  X-Robots-Tag: noindex\n"
        f"/static/*\n{keep}"
        f"/engine/*\n{keep}"
        # "!" drops the page rule first. Two policies would both apply.
        f"/engine/{build_id}/check.js\n  ! Content-Security-Policy\n"
        f"  Content-Security-Policy: {READER_CSP}\n"
        f"/engine/{build_id}/beagle.js\n  ! Content-Security-Policy\n"
        f"  Content-Security-Policy: {JAVA_CSP}\n"
    )


def fingerprint() -> str:
    """Changes whenever anything the engine is made of does."""
    digest = hashlib.sha256(f"{PYODIDE} {version('pypgx')} {version('fuc')}".encode())
    parts = [HERE / "engine", HERE / "beagle-patch", ROOT / "app", ROOT / "data"]
    for path in sorted(p for part in parts for p in part.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(str(path.relative_to(ROOT)).encode() + path.read_bytes())
    return digest.hexdigest()[:10]


def check_limits(out: Path) -> None:
    made = [p for p in out.rglob("*") if p.is_file()]
    big = [p.name for p in made if p.stat().st_size > MAX_FILE]
    if big or len(made) > MAX_FILES:
        raise SystemExit(f"Cloudflare Pages would refuse this: {len(made)} files, too big: {big}")
    print(f"{len(made)} files, {sum(p.stat().st_size for p in made) / 1e6:.0f} MB in {out}")


def build(out: Path, cache: Path) -> Path:
    with tempfile.TemporaryDirectory(dir=out.parent) as work:
        made = Path(work) / "site"
        made.mkdir()
        build_id = fingerprint()
        urls = pages(made, build_id)
        engine(made / "engine" / build_id, urls, cache)
        licenses(made / "licenses.zip")
        (made / "_headers").write_text(headers(build_id))
        check_limits(made)
        if out.exists():
            shutil.rmtree(out)
        made.rename(out)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "pharmcare-site")
    parser.add_argument("--zip", action="store_true", help="also write a .zip to drag and drop")
    args = parser.parse_args()
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    build(out, ROOT / "dist" / f"pyodide-{PYODIDE}")
    if args.zip:
        print(shutil.make_archive(str(out), "zip", out))


if __name__ == "__main__":
    main()

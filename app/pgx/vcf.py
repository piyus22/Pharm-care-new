"""VCF validation, compression and indexing.

v1 did this with :func:`os.system` and ``str.format`` on a user-supplied
filename, ignored every exit status, and wrote into a shared ``uploads/``
directory keyed by the original filename, so two users uploading
``test.vcf.gz`` clobbered each other. It also ran

    os.system("rm -r /uploads/*.tbi")

on an absolute path -- that is the filesystem root, not the application's
upload directory.

Everything here uses :func:`subprocess.run` with an argument list (no shell),
checks exit status, and writes only inside a caller-supplied job directory.
"""

from __future__ import annotations

import gzip
import io
import logging
import shutil
import subprocess
import zlib
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

#: Extensions we will accept from an upload form.
ALLOWED_SUFFIXES = (".vcf", ".vcf.gz")

#: Tools that must be on PATH. htslib ships all three.
REQUIRED_TOOLS = ("bgzip", "tabix")


class VcfError(Exception):
    """Raised for any problem preparing a VCF. Message is user-safe."""

    user_safe = True


# A few megabytes of gzip can unpack to terabytes, or to one endless line that
# is read into memory whole. These bounds sit far above any real file.
#: Bytes one file may unpack to.
MAX_UNPACKED = 20 * 1024**3
#: Past this many bytes, a file may not be packed tighter than MAX_RATIO to 1.
RATIO_FROM = 256 * 1024**2
MAX_RATIO = 250
#: One line. A cohort of thousands stays under 1 MB.
MAX_LINE = 8 * 1024**2
#: People in one file. Each is genotyped separately for every gene.
MAX_PEOPLE = 100

_DAMAGED = "That file is damaged or incomplete. Download it again and retry."


class _Bounded(io.RawIOBase):
    """Passes bytes through, and stops at the bounds above."""

    def __init__(self, raw, packed_size: int | None):
        self._raw = raw
        self._most = MAX_UNPACKED
        if packed_size is not None:
            self._most = min(self._most, max(RATIO_FROM, packed_size * MAX_RATIO))
        self._seen = 0
        self._line = 0

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        try:
            data = self._raw.read(len(buffer))
        except (EOFError, OSError, zlib.error):
            raise VcfError(_DAMAGED) from None
        size = len(data)
        self._seen += size
        first = data.find(b"\n")
        longest = self._line + (size if first < 0 else first)
        self._line = longest if first < 0 else size - data.rfind(b"\n") - 1
        if self._seen > self._most or longest > MAX_LINE:
            raise VcfError("That file unpacks to far more than a VCF should, so it was not read.")
        buffer[:size] = data
        return size

    def close(self) -> None:
        if not self.closed:
            self._raw.close()
        super().close()


def position(text: str) -> int | None:
    """A POS field as a number, or None. ``isdigit`` accepts characters that
    ``int`` refuses, and ``int`` refuses numbers thousands of digits long."""
    return int(text) if len(text) <= 10 and text.isascii() and text.isdigit() else None


@dataclass(frozen=True)
class PreparedVcf:
    """A bgzip-compressed, tabix-indexed VCF ready for PyPGx."""

    path: Path
    index: Path
    sample_count: int
    variant_count: int


def check_tools() -> list[str]:
    """Return the names of any required external tools that are missing."""
    return [tool for tool in REQUIRED_TOOLS if shutil.which(tool) is None]


def _run(args: list[str], *, stdout=None) -> subprocess.CompletedProcess:
    """Run a command with no shell, raising :class:`VcfError` on failure."""
    log.debug("run: %s", " ".join(args))
    try:
        return subprocess.run(
            args,
            stdout=stdout,
            stderr=subprocess.PIPE,
            check=True,
            text=stdout is None,
        )
    except FileNotFoundError:
        raise VcfError(f"Required tool {args[0]!r} is not installed.") from None
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode(errors="replace") if isinstance(
            exc.stderr, bytes
        ) else (exc.stderr or "")
        # The tool's own stderr goes to the log, never to the user: it names
        # server temp paths and means nothing to someone holding a VCF.
        log.warning("%s failed (exit %s): %s", args[0], exc.returncode, detail.strip()[:400])
        raise VcfError(_explain_tool_failure(args[0], detail)) from None


def _explain_tool_failure(tool: str, detail: str) -> str:
    """A message about the file, not about bgzip or tabix."""
    lowered = detail.lower()
    if "unsorted positions" in lowered or "not sorted" in lowered:
        return (
            "The VCF's records are out of order and could not be indexed. "
            "Sort it by chromosome and position (for example "
            "bcftools sort) and upload it again."
        )
    if "not compressed with bgzip" in lowered or "was bgzip used" in lowered:
        return (
            "The file looks compressed, but not with bgzip. Upload the plain "
            ".vcf, or recompress it with bgzip."
        )
    if "parse" in lowered or "malformed" in lowered or "invalid" in lowered:
        return "The VCF could not be read. Check that it is a valid VCF file."
    return "The VCF could not be prepared for genotyping. Check that it is a valid VCF file."


def validate_suffix(filename: str) -> str:
    """Return the normalised suffix, or raise if it is not an accepted type."""
    lowered = filename.lower()
    for suffix in sorted(ALLOWED_SUFFIXES, key=len, reverse=True):
        if lowered.endswith(suffix):
            return suffix
    raise VcfError(
        f"Unsupported file type. Expected one of: {', '.join(ALLOWED_SUFFIXES)}."
    )


def open_text(path: Path):
    """Open a VCF, gzip/bgzip compressed or not, within the bounds above."""
    with path.open("rb") as probe:
        magic = probe.read(2)
    if magic == b"\x1f\x8b":
        raw: io.IOBase = gzip.GzipFile(path)
        packed_size: int | None = path.stat().st_size
    else:
        raw, packed_size = path.open("rb"), None
    buffered = io.BufferedReader(_Bounded(raw, packed_size), 1 << 20)
    return io.TextIOWrapper(buffered, encoding="utf-8", errors="replace")


def inspect_vcf(path: Path, *, max_scan: int = 200_000) -> tuple[int, int]:
    """Return ``(sample_count, variant_count)`` after a cheap header check.

    Also validates that this really is a VCF. v1 accepted any file whose
    name ended in ``.vcf`` or ``.gz`` and only discovered otherwise when the
    pipeline crashed deep inside PyPGx, surfacing a raw traceback to the user.
    """
    samples = 0
    variants = 0
    saw_header = False

    try:
        with open_text(path) as handle:
            for lineno, line in enumerate(handle):
                if lineno == 0 and not line.startswith("##fileformat=VCF"):
                    raise VcfError(
                        "This does not look like a VCF file: the first line "
                        "should start with '##fileformat=VCF'."
                    )
                if line.startswith("##"):
                    continue
                if line.startswith("#CHROM"):
                    saw_header = True
                    columns = line.rstrip("\n").split("\t")
                    # Columns 0-8 are fixed; anything after is a sample.
                    samples = max(0, len(columns) - 9)
                    continue
                if saw_header:
                    variants += 1
                    if variants >= max_scan:
                        break
    except OSError:
        log.warning("Could not read an upload", exc_info=True)
        raise VcfError("The uploaded file could not be read.") from None

    if not saw_header:
        raise VcfError("The VCF has no #CHROM header line.")
    if samples == 0:
        raise VcfError(
            "The VCF contains no sample genotype columns, so no star alleles "
            "can be called from it."
        )
    if samples > MAX_PEOPLE:
        raise VcfError(
            f"This file holds {samples:,} people. The most is {MAX_PEOPLE} at a time."
        )
    if variants == 0:
        raise VcfError("The VCF header is valid but it contains no variants.")

    return samples, variants


def prepare(source: Path, workdir: Path) -> PreparedVcf:
    """Compress and index ``source`` inside ``workdir``.

    PyPGx requires BGZF compression plus a ``.tbi`` index. A plain ``gzip``
    file has the right magic bytes but cannot be indexed, so it is
    recompressed rather than trusted -- v1's ``tbi()`` used a bare
    ``try/except`` around ``os.system`` (which never raises) and so never
    actually took its recovery path.
    """
    missing = check_tools()
    if missing:
        raise VcfError(
            f"Server is missing required tools: {', '.join(missing)}. "
            f"Install htslib."
        )

    workdir.mkdir(parents=True, exist_ok=True)
    sample_count, variant_count = inspect_vcf(source)

    # Always normalise to a known-good name inside the job directory, so a
    # hostile or merely awkward filename cannot influence any path.
    target = workdir / "input.vcf.gz"
    plain = workdir / "input.vcf"

    if _is_bgzf(source):
        shutil.copyfile(source, target)
    else:
        # Decompress if needed, then bgzip.
        with open_text(source) as handle, plain.open("wt") as out:
            shutil.copyfileobj(handle, out)
        with target.open("wb") as out:
            _run(["bgzip", "-c", str(plain)], stdout=out)
        plain.unlink(missing_ok=True)

    index = target.with_suffix(target.suffix + ".tbi")
    index.unlink(missing_ok=True)
    _run(["tabix", "-p", "vcf", str(target)])

    if not index.exists():
        raise VcfError("Indexing succeeded but produced no .tbi file.")

    return PreparedVcf(
        path=target,
        index=index,
        sample_count=sample_count,
        variant_count=variant_count,
    )


def _is_bgzf(path: Path) -> bool:
    """True if ``path`` is BGZF (block gzip), not merely gzip.

    BGZF sets the FEXTRA flag and carries a 'BC' extra subfield.
    """
    try:
        with path.open("rb") as handle:
            header = handle.read(16)
    except OSError:
        return False
    if len(header) < 16 or header[:2] != b"\x1f\x8b":
        return False
    flags = header[3]
    if not flags & 0x04:  # FEXTRA
        return False
    return header[12:14] == b"BC"


def slice_region(source: Path, destination: Path, regions: list[str]) -> Path:
    """Extract ``regions`` from an indexed VCF into a new indexed VCF.

    This is the operation that makes free hosting viable. A whole-genome VCF
    is 1-10 GB, but a single pharmacogene locus is a few hundred KB. v1
    capped uploads at 5 MB while its README asked for whole-genome VCFs, so
    it could never have accepted real input.
    """
    if not regions:
        raise VcfError("No regions requested.")

    index = source.with_suffix(source.suffix + ".tbi")
    if not index.exists():
        raise VcfError(
            f"{source.name} has no .tbi index; region slicing needs one."
        )

    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(".tmp.vcf")
    with tmp.open("wb") as out:
        _run(["tabix", "-h", str(source), *regions], stdout=out)
    with destination.open("wb") as out:
        _run(["bgzip", "-c", str(tmp)], stdout=out)
    tmp.unlink(missing_ok=True)
    _run(["tabix", "-p", "vcf", str(destination)])
    return destination

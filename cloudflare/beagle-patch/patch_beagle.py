"""Make Beagle's result file complete when it runs inside a browser.

CheerpJ, the Java runtime for browsers, starts ``new FileOutputStream(file,
true)`` at the beginning of the file instead of its end. Beagle writes a
header, then appends its results, so the header was overwritten.

This changes one name in one class, ``main/WindowWriter``: the stream it
writes with becomes ``pharmcare.AppendStream`` (beside this file). Nothing
that computes a phase is touched. Beagle is GPL-3.0, which allows this as long
as the change is stated and its source is offered; both are in this folder.

    python patch_beagle.py beagle.jar AppendStream.class patched.jar
"""

import struct
import sys
import zipfile
from pathlib import Path

WRITER = "main/WindowWriter.class"
OURS = "pharmcare/AppendStream.class"
OLD = b"java/io/FileOutputStream"
NEW = b"pharmcare/AppendStream"
#: A fixed date, so that the same input always gives the same file.
WHEN = (2022, 7, 22, 14, 38, 0)


def _name(text: bytes) -> bytes:
    """A name as a class file's constant pool stores it."""
    return b"\x01" + struct.pack(">H", len(text)) + text


def patch(source: Path, stream_class: Path, target: Path) -> None:
    with zipfile.ZipFile(source) as jar, zipfile.ZipFile(target, "w") as out:

        def put(name: str, data: bytes) -> None:
            out.writestr(zipfile.ZipInfo(name, WHEN), data, zipfile.ZIP_DEFLATED)

        for name in jar.namelist():
            data = jar.read(name)
            if name == WRITER:
                if data.count(_name(OLD)) != 1:
                    raise SystemExit("This is not the Beagle version the patch was written for.")
                data = data.replace(_name(OLD), _name(NEW))
            put(name, data)
        put(OURS, stream_class.read_bytes())


if __name__ == "__main__":
    patch(*map(Path, sys.argv[1:4]))

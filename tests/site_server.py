"""Serves dist/pharmcare-site the way Cloudflare Pages does, for the tests.

Pages without ``.html``, the ``_headers`` file (including ``!``, which drops a
header set by an earlier rule), the 404 page, and no byte ranges.
"""

import fnmatch
import http.server
import mimetypes
import threading
from pathlib import Path

TYPES = {".wasm": "application/wasm", ".mjs": "text/javascript", ".js": "text/javascript"}


def rules(text: str) -> list[tuple[str, list[tuple[str, str | None]]]]:
    out: list = []
    for line in text.splitlines():
        if line and not line[0].isspace():
            out.append((line.strip(), []))
        elif line.strip().startswith("!"):
            out[-1][1].append((line.strip()[1:].strip(), None))
        elif line.strip():
            name, _, value = line.strip().partition(": ")
            out[-1][1].append((name, value))
    return out


def serve(root: Path, seen: list | None = None):
    """Starts a server on a free port. Returns it; ``server.url`` is its address."""
    table = rules((root / "_headers").read_text())

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args):
            pass

        def do_GET(self):
            path = self.path.split("?")[0]
            if seen is not None:
                seen.append((self.command, self.path))
            status = 200
            options = [path.lstrip("/"), path.strip("/") + ".html", path.strip("/") + "/index.html"]
            if path == "/":
                options = ["index.html"]
            file = next((root / o for o in options if (root / o).is_file()), None)
            if file is None or file.name == "_headers":
                status, file = 404, root / "404.html"
            headers: dict[str, str] = {}
            for pattern, items in table:
                if fnmatch.fnmatchcase(path, pattern):
                    for name, value in items:
                        if value is None:
                            headers.pop(name, None)
                        else:
                            headers[name] = f"{headers[name]}, {value}" if name in headers else value
            body = file.read_bytes()
            self.send_response(status)
            kind = TYPES.get(file.suffix) or mimetypes.guess_type(file.name)[0]
            self.send_header("Content-Type", kind or "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if seen is not None:
                seen.append((self.command, self.path))
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server

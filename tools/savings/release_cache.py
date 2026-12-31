#!/usr/bin/env python3
"""Read-through cache for GitHub release downloads, for Terminal-Bench verifiers on this VM.

    python3 release_cache.py CACHE_DIR HOST PORT

Most Terminal-Bench verifiers install uv 0.9.5 and Python 3.13 from GitHub releases, which this VM downloads at
~100 KB/s: about seven minutes per task. GET /OWNER/REPO/releases/download/... is fetched once from
https://github.com and then served from CACHE_DIR. The verifier scripts are unchanged; tbench.py only points
uv's own mirror variables (UV_INSTALLER_GITHUB_BASE_URL, UV_PYTHON_INSTALL_MIRROR) at this server. Bind it to
the Docker bridge address, not to a public interface.
"""

import http.server
import re
import shutil
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

NAME = r"(?!\.\.?(?:/|$))[A-Za-z0-9_.-]+"  # never "." or "..": the path is also the file under CACHE
ASSET = r"(?!\.\.?(?:/|$))[A-Za-z0-9_.+%-]+"
ALLOWED = re.compile(rf"^/{NAME}/{NAME}/releases/download/{ASSET}/{ASSET}$")
LOCK, LOCKS = threading.Lock(), {}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if not ALLOWED.match(self.path):
            return self.send_error(404)
        target = CACHE / self.path.lstrip("/")
        with LOCK:
            lock = LOCKS.setdefault(self.path, threading.Lock())
        with lock:  # one download per file; a second verifier waits for that copy, not for other files
            if not target.exists():
                try:
                    with urllib.request.urlopen("https://github.com" + self.path, timeout=900) as upstream:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        partial = target.with_suffix(target.suffix + ".part")
                        with open(partial, "wb") as out:
                            shutil.copyfileobj(upstream, out)
                        partial.replace(target)
                except urllib.error.HTTPError as error:
                    return self.send_error(error.code)
        self.send_response(200)
        self.send_header("Content-Length", str(target.stat().st_size))
        self.send_header("Content-Type", "application/octet-stream")
        self.end_headers()
        with open(target, "rb") as f:
            shutil.copyfileobj(f, self.wfile)


if __name__ == "__main__":
    CACHE = Path(sys.argv[1]).resolve()
    http.server.ThreadingHTTPServer((sys.argv[2], int(sys.argv[3])), Handler).serve_forever()

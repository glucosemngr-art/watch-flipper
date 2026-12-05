"""Local stand-in for GitHub, for testing the dashboard without real accounts.

Serves docs/ at http://localhost:PORT/ and a fake contents API at /api/repos/<owner>/<repo>/contents/<file>
backed by a folder (the "data branch"). Open http://localhost:PORT/?api=/api&raw=/raw (token optional).
Usage: python tools/mock_github.py DATA_DIR [PORT]
"""
import base64
import hashlib
import http.server
import json
import re
import subprocess
import os
import sys
import threading
import urllib.parse

DATA = os.path.abspath(sys.argv[1])
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8765
DOCS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs")
LOCK = threading.Lock()


def blob_sha(b):
    return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=DOCS, **k)

    def log_message(self, fmt, *args):
        sys.stderr.write("[mock] " + fmt % args + "\n")

    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _file(self):
        path = urllib.parse.urlparse(self.path).path
        parts = path.split("/contents/", 1)
        if not path.startswith("/api/repos/") or len(parts) != 2:
            return None
        rel = os.path.normpath(parts[1]).replace("\\", "/")
        if rel.startswith("..") or os.path.isabs(rel):
            return None
        return os.path.join(DATA, rel)

    def do_GET(self):
        if self.path.startswith("/raw/"):  # like raw.githubusercontent.com/<owner>/<repo>/data/<file>
            f = os.path.join(DATA, os.path.basename(urllib.parse.urlparse(self.path).path))
            if not os.path.exists(f):
                return self._json(404, {"message": "Not Found"})
            b = open(f, "rb").read()
            self.send_response(200)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            return self.wfile.write(b)
        if not self.path.startswith("/api/"):
            return super().do_GET()
        if self.headers.get("Authorization", "") == "Bearer bad":
            return self._json(401, {"message": "Bad credentials"})
        f = self._file()
        if not f or not os.path.exists(f):
            return self._json(404, {"message": "Not Found"})
        with open(f, "rb") as fh:
            b = fh.read()
        self._json(200, {"sha": blob_sha(b), "content": base64.b64encode(b).decode(), "encoding": "base64"})

    def do_PUT(self):
        f = self._file()
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with LOCK:
            cur = blob_sha(open(f, "rb").read()) if os.path.exists(f) else None
            if cur != body.get("sha"):
                return self._json(409, {"message": f"sha mismatch: is {cur}"})
            b = base64.b64decode(body["content"])
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "wb") as fh:
                fh.write(b)
        self._json(200, {"content": {"sha": blob_sha(b)}})

    def do_POST(self):  # repository_dispatch: run MOCK_LOOKUP <id> (a test stand-in for the lookup workflow)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if not self.path.endswith("/dispatches"):
            return self._json(404, {"message": "Not Found"})
        cmd = os.environ.get("MOCK_LOOKUP")
        rid = (body.get("client_payload") or {}).get("id", "")
        if cmd and re.fullmatch(r"[0-9a-z-]{6,40}", rid):
            subprocess.Popen(cmd.split() + [rid])
        self.send_response(204)
        self.end_headers()


print(f"mock GitHub on http://localhost:{PORT}/?api=/api  (data: {DATA})")
http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()

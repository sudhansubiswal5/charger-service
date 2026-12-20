"""Serve the operations frontend on port 3000 (or $FRONTEND_PORT).

Serves the static files in public/, plus /config.js, which tells the page
where the API lives ($API_URL, default http://localhost:8000). Standard
library only, so there's nothing to install.

Usage:
    python serve.py
    API_URL=http://localhost:9000 FRONTEND_PORT=3001 python serve.py
"""

import json
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PUBLIC_DIR = Path(__file__).resolve().parent / "public"
API_URL = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")
PORT = int(os.environ.get("FRONTEND_PORT", "3000"))
HOST = os.environ.get("HOST", "0.0.0.0")


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        # The page loads /config.js before app.js; we generate it so the API
        # address comes from the environment, not from a hard-coded value.
        if self.path.split("?")[0] == "/config.js":
            body = f"window.API_URL = {json.dumps(API_URL)};\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def list_directory(self, path):
        # Don't show a directory listing for unknown folders.
        self.send_error(404)
        return None


if __name__ == "__main__":
    handler = partial(Handler, directory=str(PUBLIC_DIR))
    server = ThreadingHTTPServer((HOST, PORT), handler)
    print(f"Frontend on http://localhost:{PORT}  (API_URL={API_URL})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass

"""The real screens on the pretend computer, in an ordinary browser. For looking at and testing the design.

    python tests/devserver.py 8765
"""

import json
import os
import sys
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]
BRIDGE = b"""<script>window.pywebview={api:new Proxy({},{get:(_,n)=>(...a)=>fetch('/api/'+n,{method:'POST',body:JSON.stringify(a)}).then(r=>r.json())})};</script>"""


def serve(port, api):
    from nyenz_agent.paths import ui_dir

    class H(SimpleHTTPRequestHandler):
        def __init__(self, *a):
            super().__init__(*a, directory=str(ui_dir()))

        def do_GET(self):
            if self.path in {"/", "/bar"}:
                page = (ui_dir() / ("bar.html" if self.path == "/bar" else "index.html")).read_bytes()
                page = page.replace(b"script-src 'self' 'unsafe-eval'", b"script-src 'self' 'unsafe-inline'")
                body = page.replace(b'<script src="icons.js">', BRIDGE + b'<script src="icons.js">')
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(body)
            else:
                super().do_GET()

        def do_POST(self):
            args = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            name = self.path.removeprefix("/api/")
            body = json.dumps(getattr(api, name)(*args) if not name.startswith("_") else {"ok": False, "error": "no"}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
    return httpd


if __name__ == "__main__":
    os.environ.setdefault("NYENZ_AGENT_HOME", tempfile.mkdtemp())
    from fakes import FakeDesktop

    from nyenz_agent.api import Api

    serve(int(sys.argv[1]), Api(FakeDesktop(), watch_input=False)).serve_forever()

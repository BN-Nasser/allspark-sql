#!/usr/bin/env python3
"""Mock-test update_dockerhub_overview.py against a local fake Hub API.

Run 1 creates the repo (PATCH 404 -> POST -> PATCH), run 2 PATCHes the
existing repo. Asserts the PAT is exchanged for a JWT, never printed, and
the overview/description land intact. No network beyond 127.0.0.1.
"""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

store = {}


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_POST(self):
        body = self._body()
        if self.path == "/v2/auth/token":
            assert body == {"identifier": "bnnasser", "secret": "pat-test"}, body
            return self._send(200, {"access_token": "jwt-test"})
        assert self.headers.get("Authorization") == "Bearer jwt-test"
        assert self.path == "/v2/repositories/"
        assert body["is_private"] is False
        key = f"{body['namespace']}/{body['name']}"
        store[key] = {"description": body["description"],
                      "full_description": body["full_description"]}
        return self._send(201, {"name": body["name"]})

    def do_PATCH(self):
        assert self.headers.get("Authorization") == "Bearer jwt-test"
        body = self._body()
        key = "/".join(self.path.strip("/").split("/")[2:4])
        if key not in store:
            return self._send(404, {"detail": "not found"})
        store[key].update(body)
        return self._send(200, store[key])

    def do_GET(self):
        key = "/".join(self.path.strip("/").split("/")[2:4])
        return self._send(200, store[key]) if key in store else self._send(404, {})

    def log_message(self, *args):
        pass


def main():
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = {
        **os.environ,
        "DOCKERHUB_USERNAME": "bnnasser",
        "DOCKERHUB_TOKEN": "pat-test",
        "DOCKERHUB_API": f"http://127.0.0.1:{server.server_port}/v2",
    }
    script = str(Path(__file__).with_name("update_dockerhub_overview.py"))
    for run in (1, 2):  # 1st creates the repo, 2nd PATCHes the existing one
        result = subprocess.run([sys.executable, script], env=env,
                                capture_output=True, text=True)
        print(f"run{run} rc={result.returncode}")
        print(result.stdout.strip())
        print(result.stderr.strip())
        assert result.returncode == 0
        assert "pat-test" not in result.stdout + result.stderr
    assert set(store) == {"bnnasser/allspark-sql"}, store.keys()
    repo = store["bnnasser/allspark-sql"]
    assert len(repo["full_description"]) > 3000
    assert len(repo["description"]) <= 100
    print("MOCK TEST PASS", {"bnnasser/allspark-sql": len(repo["full_description"])})
    return 0


if __name__ == "__main__":
    sys.exit(main())

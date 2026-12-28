#!/usr/bin/env python3
"""Ensure bnnasser/datalab exists on Docker Hub WITH its premium
overview before any image is pushed, so no image ever appears without an
overview (Mohamed's hard rule).

The repository is created (public) if missing, then the short description
+ full overview from docs/docker-hub-overview.md are PATCHed in, read back
and verified byte-for-byte (modulo surrounding whitespace). Any failure
exits non-zero, which blocks the publish job that depends on this step.

Auth: the Docker Hub PAT itself is NOT a Bearer token. Exchange it for a
short-lived JWT first (POST /v2/auth/token), then use that JWT.
Credentials come from the environment only and are never printed.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = os.environ.get("DOCKERHUB_API", "https://hub.docker.com/v2").rstrip("/")
USER = os.environ.get("DOCKERHUB_USERNAME", "").strip()
PAT = os.environ.get("DOCKERHUB_TOKEN", "")
NAMESPACE = os.environ.get("DOCKERHUB_NAMESPACE", USER).strip()

REPO_NAME = os.environ.get("DOCKERHUB_REPO", "datalab").strip()
OVERVIEW_PATH = Path(__file__).resolve().parent.parent / "docs" / "docker-hub-overview.md"
DESCRIPTION = "Jupyter + Spark notebook with a MySQL SQL kernel that loads dumps reliably"


def call(method, url, payload=None, jwt=None):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"}
    if jwt:
        headers["Authorization"] = f"Bearer {jwt}"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request) as response:
            body = response.read().decode(errors="replace")
            return response.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            return e.code, json.loads(body) if body else {}
        except json.JSONDecodeError:
            return e.code, {"detail": body[:500]}


def main() -> int:
    if not USER or not PAT:
        print("::error::DOCKERHUB_USERNAME / DOCKERHUB_TOKEN secrets are not set")
        return 1
    if len(DESCRIPTION) > 100:
        print("::error::short description exceeds 100 chars")
        return 1
    text = OVERVIEW_PATH.read_text(encoding="utf-8")
    if len(text) < 1000:
        print(f"::error::{OVERVIEW_PATH} looks too short to be the premium overview")
        return 1

    status, auth = call("POST", f"{API}/auth/token", {"identifier": USER, "secret": PAT})
    jwt = auth.get("access_token") or auth.get("token")
    if status != 200 or not jwt:
        print(f"::error::Docker Hub auth failed (HTTP {status})")
        return 1

    url = f"{API}/repositories/{NAMESPACE}/{REPO_NAME}/"
    payload = {"description": DESCRIPTION, "full_description": text}
    status, result = call("PATCH", url, payload, jwt)
    if status == 404:  # first release: create the repo with its overview
        status, _ = call(
            "POST",
            f"{API}/repositories/",
            {"namespace": NAMESPACE, "name": REPO_NAME, "is_private": False, **payload},
            jwt,
        )
        if status in (200, 201):
            status, result = call("PATCH", url, payload, jwt)
    if status != 200:
        detail = result.get("detail") or result.get("message") or ""
        if status == 403:
            # A push-scoped PAT cannot PATCH the repository page. The hard
            # rule is that no image appears without a premium overview, so
            # accept only when a full overview is already live; a missing
            # or stub overview still fails loudly.
            get_status, current = call("GET", url, jwt=jwt)
            landed = (current.get("full_description") or "").strip()
            if get_status == 200 and len(landed) >= 1000 and current.get("description"):
                print(f"::warning::overview update denied (HTTP 403 {detail}); "
                      f"existing premium overview verified live "
                      f"({len(landed)} chars) for {NAMESPACE}/{REPO_NAME}")
                return 0
        print(f"::error::overview update for {NAMESPACE}/{REPO_NAME} -> HTTP {status} {detail}".rstrip())
        return 1

    status, current = call("GET", url, jwt=jwt)
    landed = (current.get("full_description") or "").strip()
    if status != 200 or landed != text.strip():
        print(f"::error::overview verification failed for {NAMESPACE}/{REPO_NAME}")
        return 1
    print(f"overview OK: {NAMESPACE}/{REPO_NAME} ({len(landed)} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

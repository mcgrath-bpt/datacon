"""OpenMetadata HTTP client for the finite publisher."""

import base64
from pathlib import Path
import os
from urllib.parse import urlsplit

BASE = "http://openmetadata:8585/api/v1/"
TOKEN = None


def remote_origin(url):
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment
            or any(char.isspace() or char == chr(92) for char in url)):
        raise ValueError("Expected an HTTPS catalogue origin without credentials or path")
    return "https://" + parsed.netloc


def login(remote=False):
    import requests
    global TOKEN, BASE
    if remote:
        BASE = remote_origin(os.environ["DATACON_CATALOGUE_URL"]) + "/api/v1/"
        TOKEN = Path("/run/secrets/remote_token").read_text().strip()
        if not TOKEN:
            raise ValueError("Missing remote token")
        return
    if requests.get(BASE + "tables", timeout=15, allow_redirects=False).status_code not in (401, 403):
        raise RuntimeError("Anonymous table access was not denied")
    password = Path("/run/secrets/catalogue_admin").read_bytes().strip()
    response = requests.post(BASE + "users/login", json={"email": "admin@open-metadata.org",
                              "password": base64.b64encode(password).decode()}, timeout=30, allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError(f"Catalogue authentication failed ({response.status_code})")
    TOKEN = response.json()["accessToken"]


def request(method, path, body=None, *, optional=False):
    import requests

    headers = {"Authorization": "Bearer " + TOKEN}
    if method == "PATCH":
        headers["Content-Type"] = "application/json-patch+json"
    response = requests.request(method, BASE + path, headers=headers,
                                json=body, timeout=30, allow_redirects=False)
    if optional and response.status_code == 404:
        return None
    if response.status_code not in (200, 201, 204):
        raise RuntimeError(f"{method} {path} failed ({response.status_code})")
    return response.json() if response.content else None

"""Authenticated requests to the team API with no redirects."""
from contextlib import closing
from http.client import HTTPConnection, HTTPSConnection
import json
import os
from urllib.parse import urlsplit


class APIError(Exception):
    def __init__(self, status):
        super().__init__(f"Team API returned HTTP {status}.")
        self.status = status


def send(token, path, body=None, key=None, *, timeout=10):
    headers = {"Authorization": f"Bearer {token}"}
    if key is not None:
        headers["Idempotency-Key"] = key
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode()

    url = urlsplit(os.getenv("SHELL_TEAM_URL", "http://127.0.0.1:8080"))
    if (not url.hostname or url.username is not None or url.path not in ("", "/")
            or url.query or url.fragment):
        raise SystemExit("SHELL_TEAM_URL must be an origin without credentials or a path.")
    if url.scheme == "https":
        transport = HTTPSConnection
    elif url.scheme == "http" and url.hostname in ("127.0.0.1", "::1", "localhost"):
        transport = HTTPConnection
    else:
        raise SystemExit("SHELL_TEAM_URL requires HTTPS outside loopback.")

    port = url.port if url.port is not None else transport.default_port
    with closing(transport(url.hostname, port, timeout=timeout)) as conn:
        conn.request("GET" if body is None else "POST", "/v1" + path, body, headers)
        with conn.getresponse() as response:
            if not 200 <= response.status < 300:
                raise APIError(response.status)
            return json.load(response)

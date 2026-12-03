r"""The quality check app's API.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m qc_app.backend.server

Locally that keeps users and feedback in data/qc/ (see store.FileStore) and
takes "dev" as access code and admin key. In Azure the environment sets:

    QC_TABLES_CONNECTION  this app's own storage account -> TableStore,
                          plus daily snapshots to blob (snapshots.py)
    QC_ACCESS_CODE        the one code everyone types; never in the repo
    QC_ADMIN_KEY          for the export and backups; never in the page
    QC_ALLOWED_ORIGIN     the Pages origin, comma-separated if several
    QC_TRACKS_DIR         the track tiles, from the same file share folder
                          the validation app uses (read-only)

A separate app from the validation and consensus APIs: it reads nothing of
theirs and can change nothing of theirs. Stateless.

## Routes

    GET  /health
    GET  /api/users                     [access code] every user
    POST /api/users                     [access code] {name, regions} -> a new user
    POST /api/regions                   [access code] {user, regions}
    GET  /api/feedback?user=ID          [access code] that user's feedback
    POST /api/feedback                  [access code] {user, corridor, patch, opId, clientTs}
    POST /api/reset                     [access code] {user: "test"} only
    GET  /api/admin/dump                [admin key]   everything, for export and backup
    GET  /tiles/tracks/index.json       [access code] which track tiles exist
    GET  /tiles/tracks/Z/X/Y.png        [access code] one track tile
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import sys
import threading
import time
import traceback
import unicodedata
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from . import store as store_module
from .feedback import TEST_USER, Corridors, clean_name, clean_regions, validate_patch

DATA = Path(__file__).resolve().parents[2] / "data"
DEFAULT_DATA = DATA / "qc"
TRACKS = Path(os.environ.get("QC_TRACKS_DIR") or DATA / "validation" / "tracks")
TILE_PATH = re.compile(r"^/tiles/tracks/(\d{1,2})/(\d{1,7})/(\d{1,7})\.png$")
USER_ID = re.compile(r"^[a-z0-9-]{1,40}$")
MAX_BODY = 64 * 1024
WRONG_CODE_DELAY_S = 1.0
# The code is shared widely, so new users are rate limited per address.
NEW_USERS_PER_HOUR = 20
MAX_USERS = 2000


def _normal(code: str) -> str:
    """A code as typed, give or take case and surrounding space."""
    return unicodedata.normalize("NFC", code.strip()).casefold()


class HttpError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class RateLimit:
    """At most `limit` events per address in the last hour."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._seen: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            times = self._seen.setdefault(key, deque())
            while times and now - times[0] > 3600:
                times.popleft()
            if len(times) >= self.limit:
                return False
            times.append(now)
            return True


class Handler(BaseHTTPRequestHandler):
    store: store_module.Store
    corridors: Corridors
    access_code: str
    admin_key: str
    allowed_origins: set[str]
    new_users: RateLimit
    snapshots: Any = None

    def _written(self) -> None:
        if self.snapshots is not None:
            self.snapshots.mark()

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(f"{self.address_string()} {fmt % args}\n")

    # --- plumbing ----------------------------------------------------------

    def _client(self) -> str:
        # Container Apps' ingress puts the caller first in X-Forwarded-For.
        return (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[0].strip()

    def _cors(self) -> None:
        origin = self.headers.get("Origin")
        if origin and (origin in self.allowed_origins or "*" in self.allowed_origins):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Access-Code, X-Admin-Key")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Max-Age", "86400")

    def _json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            raise HttpError(413, "body too large")
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError as e:
            raise HttpError(400, f"invalid JSON: {e}") from None
        if not isinstance(body, dict):
            raise HttpError(400, "body must be a JSON object")
        return body

    def _check(self, header: str, secret: str, query: dict | None = None) -> None:
        given = unquote(self.headers.get(header) or "") or ((query or {}).get("code") or [""])[0]
        if not hmac.compare_digest(_normal(given).encode(), _normal(secret).encode()):
            time.sleep(WRONG_CODE_DELAY_S)
            raise HttpError(401, "wrong code")

    @staticmethod
    def _user_id(value: Any) -> str:
        if not isinstance(value, str) or not USER_ID.match(value):
            raise HttpError(400, "user must be a user id")
        return value

    def _regions(self, value: Any) -> list[str]:
        try:
            return clean_regions(value, self.corridors.regions)
        except ValueError as e:
            raise HttpError(400, str(e)) from None

    def _dispatch(self, method: str) -> None:
        try:
            url = urlparse(self.path)
            route = (method, url.path.rstrip("/") or "/")
            if route == ("GET", "/health"):
                return self._json({"ok": True, "store": self.store.name,
                                   "corridors": len(self.corridors.classes),
                                   "version": os.environ.get("QC_VERSION", "dev")})
            if url.path.startswith("/tiles/tracks/"):
                self._check("X-Access-Code", self.access_code, parse_qs(url.query))
                return self._tile(url.path)
            if url.path.startswith("/api/admin/"):
                self._check("X-Admin-Key", self.admin_key)
            elif url.path.startswith("/api/"):
                self._check("X-Access-Code", self.access_code)
            handler = ROUTES.get(route)
            if handler is None:
                raise HttpError(404, f"no route {method} {url.path}")
            self._json(handler(self, parse_qs(url.query)))
        except HttpError as e:
            self._json({"error": str(e)}, e.status)
        except store_module.UnknownUser:
            self._json({"error": "Fant ikke brukeren"}, 404)
        except Exception as e:      # noqa: BLE001 - the client must hear something
            traceback.print_exc()
            self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    def _tile(self, path: str) -> None:
        if path == "/tiles/tracks/index.json":
            file, content_type = TRACKS / "index.json", "application/json"
        else:
            match = TILE_PATH.match(path)
            if not match:
                raise HttpError(404, "no such tile")
            z, x, y = match.groups()
            file, content_type = TRACKS / z / x / f"{y}.png", "image/png"
        if not file.is_file():
            raise HttpError(404, "no such tile")
        body = file.read_bytes()
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache" if content_type == "application/json"
                         else "private, max-age=86400")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:      # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:     # noqa: N802
        self._dispatch("POST")

    # --- routes --------------------------------------------------------------

    def users(self, _query: dict) -> Any:
        return self.store.users()

    def add_user(self, _query: dict) -> Any:
        body = self._body()
        try:
            name = clean_name(body.get("name"))
        except ValueError as e:
            raise HttpError(400, str(e)) from None
        regions = self._regions(body.get("regions"))
        if len(self.store.users()) >= MAX_USERS:
            raise HttpError(429, "For mange brukere")
        if not self.new_users.allow(self._client()):
            raise HttpError(429, "For mange nye brukere herfra – prøv igjen senere")
        try:
            user = self.store.add_user(name, regions)
        except store_module.NameTaken:
            raise HttpError(409, "Navnet er tatt – velg det i listen, eller skriv det litt annerledes") from None
        self._written()
        return user

    def set_regions(self, _query: dict) -> Any:
        body = self._body()
        user = self.store.set_regions(self._user_id(body.get("user")), self._regions(body.get("regions")))
        self._written()
        return user

    def feedback(self, query: dict) -> Any:
        user = self._user_id((query.get("user") or [None])[0])
        return {"user": user, "feedback": {str(cid): v for cid, v in self.store.feedback(user).items()}}

    def write_feedback(self, _query: dict) -> Any:
        body = self._body()
        user = self._user_id(body.get("user"))
        corridor = body.get("corridor")
        if isinstance(corridor, bool) or not isinstance(corridor, int) or corridor not in self.corridors.classes:
            raise HttpError(400, "corridor must be the id of a corridor on the map")
        op_id = body.get("opId")
        if not isinstance(op_id, str) or not 8 <= len(op_id) <= 64 or not op_id.isalnum():
            raise HttpError(400, "opId must be 8-64 letters and digits")
        try:
            patch = validate_patch(body.get("patch"), corridor, self.corridors)
        except ValueError as e:
            raise HttpError(400, str(e)) from None
        row = self.store.apply(user, corridor, patch, op_id, str(body.get("clientTs", ""))[:40])
        self._written()
        return {"corridor": corridor, "feedback": row}

    def reset(self, _query: dict) -> Any:
        if self._body().get("user") != TEST_USER["id"]:
            raise HttpError(403, "only the test user can be reset")
        removed = self.store.reset(TEST_USER["id"])
        self._written()
        return {"removed": removed}

    def dump(self, _query: dict) -> Any:
        return self.store.dump()


ROUTES = {
    ("GET", "/api/users"): Handler.users,
    ("POST", "/api/users"): Handler.add_user,
    ("POST", "/api/regions"): Handler.set_regions,
    ("GET", "/api/feedback"): Handler.feedback,
    ("POST", "/api/feedback"): Handler.write_feedback,
    ("POST", "/api/reset"): Handler.reset,
    ("GET", "/api/admin/dump"): Handler.dump,
}


def make_server(host: str, port: int, store: store_module.Store, corridors: Corridors, *,
                access_code: str, admin_key: str, allowed_origins: set[str],
                snapshots: Any = None) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {
        "store": store, "corridors": corridors, "access_code": access_code, "admin_key": admin_key,
        "allowed_origins": allowed_origins, "snapshots": snapshots,
        "new_users": RateLimit(NEW_USERS_PER_HOUR),
    })
    return ThreadingHTTPServer((host, port), handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m qc_app.backend.server", description=__doc__.split("\n\n")[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8795)
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA,
                        help="where the file store keeps its log, when no QC_TABLES_CONNECTION is set")
    args = parser.parse_args(argv)

    in_azure = bool(os.environ.get("QC_TABLES_CONNECTION"))
    access_code = os.environ.get("QC_ACCESS_CODE", "" if in_azure else "dev")
    admin_key = os.environ.get("QC_ADMIN_KEY", "" if in_azure else "dev")
    if not access_code or not admin_key:
        print("QC_ACCESS_CODE and QC_ADMIN_KEY must be set", file=sys.stderr)
        return 2
    origins = os.environ.get("QC_ALLOWED_ORIGIN", "http://localhost:5179")

    corridors = Corridors()
    if not corridors.classes:
        print("backend/corridors.json is missing: run `python -m qc_app.prepare`", file=sys.stderr)
        return 2
    store = store_module.open_store(args.data)
    snapshots = None
    if in_azure:
        from .snapshots import Snapshotter
        snapshots = Snapshotter(store, os.environ["QC_TABLES_CONNECTION"])
        snapshots.start()
    server = make_server(args.host, args.port, store, corridors, access_code=access_code, admin_key=admin_key,
                         allowed_origins={o.strip() for o in origins.split(",") if o.strip()},
                         snapshots=snapshots)
    print(f"quality check API on http://{args.host}:{args.port}  (store: {store.name}, "
          f"{len(corridors.classes)} corridors)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

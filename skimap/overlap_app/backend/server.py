r"""The local server behind Overlappvalg. Standard library only, as
Korridorjustering's; localhost, no access code.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m overlap_app.backend.server     # :8797

    GET  /api/session?meeting=             meetings, steps, presets, that meeting's cases and choices
    GET  /api/picture?meeting=&case=&config=   {png, bounds, kept_pct, shown_ha}; config is a
                                           Config key or "raw". Drawn now if not drawn before.
    GET  /api/outlines?meeting=&case=      each corridor's outline as drawn on its own (GeoJSON)
    POST /api/choice                       {meeting, case, patch: {best?, ok?, note?}} -> the row
    GET  /png/<meeting>/<case>/<file>.png

Choices are data/overlap_review/choices.json, per meeting and corridor id;
`overlap_app.build` never touches it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import threading
import traceback
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

from . import engine
from .engine import MEETINGS, OUT, PRESETS, REACH_STEPS, RIM_STEPS, Config

PNG = re.compile(r"/png/(m\d{8})/(\d{4,5})/(raw|f(?:all|\d{1,4})-k\d{1,3}(?:-e15|-e10|-e|-n)?)\.png")
MAX_BODY = 16 * 1024


class Choices:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()

    def load(self) -> dict[str, dict[str, Any]]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def patch(self, meeting: str, case: int, patch: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            data = self.load()
            rows = data.setdefault(meeting, {})
            row = {"best": None, "ok": [], "note": "", **rows.get(str(case), {}), **patch}
            if row["best"] not in (None, "ingen") and row["best"] not in row["ok"]:
                row["ok"] = [*row["ok"], row["best"]]
            row["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            rows[str(case)] = row
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
            return row


class App:
    """The choices, the cases on disk, and the world - read in the background,
    since only a configuration never drawn before needs it."""

    def __init__(self, choices: Path):
        self.choices = Choices(choices)
        self._world: Optional[engine.World] = None
        self._world_error: Optional[str] = None
        self._ready = threading.Event()
        self._draw = threading.Lock()
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        try:
            self._world = engine.World()
            print(f"  ready: {len(self._world.tifs)} corridors read", flush=True)
        except Exception as e:  # shown on the page when a picture needs it
            traceback.print_exc()
            self._world_error = str(e)
        self._ready.set()

    def world(self) -> engine.World:
        self._ready.wait()
        if self._world is None:
            raise RuntimeError(f"kunne ikke lese korridorene: {self._world_error}")
        return self._world

    @staticmethod
    def cases(meeting: str) -> Optional[dict[str, Any]]:
        path = OUT / meeting / "cases.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None

    def session(self, meeting: str) -> dict[str, Any]:
        chosen = self.choices.load()
        meetings = []
        for mid, label in MEETINGS.items():
            c = self.cases(mid)
            meetings.append({"id": mid, "label": label, "built": c is not None,
                             "cases": len(c["cases"]) if c else 0, "chosen": len(chosen.get(mid, {}))})
        c = self.cases(meeting)
        return {
            "meetings": meetings, "meeting": meeting,
            "steps": {"reach": REACH_STEPS, "rim": RIM_STEPS},
            "presets": [{"letter": l, "label": label, "key": cfg.key, "about": about}
                        for l, label, cfg, about in PRESETS],
            "built": c is not None, "made": c["made"] if c else None,
            "leftOut": c["left_out"] if c else [], "cases": c["cases"] if c else [],
            "choices": chosen.get(meeting, {}),
        }

    def case(self, meeting: str, cid: int) -> dict[str, Any]:
        c = self.cases(meeting)
        for case in (c or {}).get("cases", []):
            if case["id"] == cid:
                return case
        raise KeyError(f"ingen sak {cid} i {meeting}")

    def picture(self, meeting: str, cid: int, key: str) -> dict[str, Any]:
        case = self.case(meeting, cid)
        cfg = None if key == "raw" else Config.parse(key)
        png = engine.case_dir(meeting, cid) / f"{key}.png"
        meta = png.with_suffix(".json")
        if not (png.is_file() and meta.is_file()):
            world = self.world()
            with self._draw:       # one drawing at a time; the next click waits
                if not (png.is_file() and meta.is_file()):
                    scene = world.scene(cid, case["window"])
                    scene.draw_raw(png) if cfg is None else scene.draw(cfg, png)
        out = json.loads(meta.read_text(encoding="utf-8"))
        out["png"] = f"/png/{meeting}/{cid:04d}/{key}.png?v={int(png.stat().st_mtime)}"
        return out

    def outlines(self, meeting: str, cid: int) -> dict[str, Any]:
        case = self.case(meeting, cid)
        path = engine.case_dir(meeting, cid) / "outlines.json"
        if not path.is_file():
            with self._draw:
                path.write_text(json.dumps(self.world().scene(cid, case["window"]).outlines()), encoding="utf-8")
        return json.loads(path.read_text(encoding="utf-8"))

    def choose(self, body: dict[str, Any]) -> dict[str, Any]:
        meeting, cid, patch = body.get("meeting"), body.get("case"), body.get("patch") or {}
        if meeting not in MEETINGS or not isinstance(cid, int):
            raise ValueError("ukjent møte eller sak")
        self.case(meeting, cid)
        clean: dict[str, Any] = {}
        if "best" in patch:
            best = patch["best"]
            if best not in (None, "ingen"):
                Config.parse(best)
            clean["best"] = best
        if "ok" in patch:
            ok = patch["ok"] or []
            for k in ok:
                Config.parse(k)
            clean["ok"] = sorted(set(ok))
        if "note" in patch:
            clean["note"] = str(patch["note"] or "")[:4000]
        return self.choices.patch(meeting, cid, clean)


class Handler(BaseHTTPRequestHandler):
    app: App

    def log_message(self, fmt, *args):
        pass

    def _send(self, status: int, body: bytes, kind: str, cache: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: Any, status: int = 200) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _guard(self, fn) -> None:
        try:
            fn()
        except KeyError as e:
            self._json({"error": str(e).strip("'\"")}, 404)
        except ValueError as e:
            self._json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            self._json({"error": str(e) or "serverfeil"}, 500)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}

        def run():
            meeting = q.get("meeting", next(iter(MEETINGS)))
            if url.path != "/api/session" and url.path.startswith("/api/") and meeting not in MEETINGS:
                raise ValueError("ukjent møte")
            if url.path == "/api/session":
                if meeting not in MEETINGS:
                    raise ValueError("ukjent møte")
                return self._json(self.app.session(meeting))
            if url.path == "/api/picture":
                return self._json(self.app.picture(meeting, int(q.get("case", "")), q.get("config", "")))
            if url.path == "/api/outlines":
                return self._json(self.app.outlines(meeting, int(q.get("case", ""))))
            m = PNG.fullmatch(url.path)
            if m:
                path = OUT / m.group(1) / "png" / m.group(2) / f"{m.group(3)}.png"
                if not path.is_file():
                    raise KeyError("finnes ikke")
                return self._send(200, path.read_bytes(), "image/png", cache=True)
            raise KeyError("finnes ikke")

        self._guard(run)

    def do_POST(self) -> None:
        def run():
            if urlparse(self.path).path != "/api/choice":
                raise KeyError("finnes ikke")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise ValueError("for stor")
            return self._json(self.app.choose(json.loads(self.rfile.read(length) or b"{}")))

        self._guard(run)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8797)
    ap.add_argument("--choices", type=Path, default=OUT / "choices.json", help="a copy, for testing")
    args = ap.parse_args()
    Handler.app = App(args.choices)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Overlappvalg API on http://127.0.0.1:{args.port} (choices: {args.choices}); reading the corridors ...",
          flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()

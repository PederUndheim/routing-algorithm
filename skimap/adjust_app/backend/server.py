r"""The local server behind Korridorjustering. Standard library only, as the
corridor review's is; localhost, no access code.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m adjust_app.backend.server

    GET  /api/session                     the corridors, meetings, width steps, models, and the rows so far
    GET  /api/corridor/<id>               one corridor: consensus, experts, its tours and their models
    GET  /api/final/<id>                  the final corridor's picture: {png, bounds}
    GET  /api/band?fid=&model=&pct=       one tour's band at that width: {png, bounds}
                                          (409 for a width only routing can make)
    POST /api/plan                        {corridor, patch} -> the stored row
    GET  /api/merged/<id>                 the corridor built from its legs, per corridor it becomes,
                                          with what is wrong with it (backend/merge.py)
    GET  /png/merged/<name>.png
    POST /api/refresh                     fresh consensus + validation from the live apps (backend/fresh.py)
    POST /api/reload                      read the models' routes and bands again (after routing)
    GET  /api/route                       the Rut på nytt run: {running, step, rc, ...} (backend/reroute.py)
    POST /api/route                       start adjust_app/scripts/route_all.sh; reads the routes again when done
    GET  /png/final/<id>.png              the pictures
    GET  /png/band/<model>/<pct>/<fid>.png
    GET  /tiles/tracks/index.json, /tiles/tracks/Z/X/Y.png   the validation's track tiles
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

from skimap import paths

from . import inputs as inputs_module
from . import corridors as corridors_module
from . import fresh as fresh_module
from . import legs as legs_module
from . import merge as merge_module
from .corridors import Bands
from .reroute import Reroute
from .store import Store, done

TRACKS = paths.DATA / "validation" / "tracks"
MAX_BODY = 64 * 1024

CORRIDOR = re.compile(r"/api/corridor/(\d{1,5})")
FINAL = re.compile(r"/api/final/(\d{1,5})")
MERGED = re.compile(r"/api/merged/(\d{1,5})")
MERGED_PNG = re.compile(r"/png/merged/(\d{4,5})\.png")
FINAL_PNG = re.compile(r"/png/final/(\d{1,5})\.png")
BAND_PNG = re.compile(r"/png/band/([A-Za-z0-9_.-]{1,64})/(\d{1,2}(?:\.\d{1,2})?)/(\d{1,9})\.png")
TILE = re.compile(r"/tiles/tracks/(\d{1,2})/(\d{1,7})/(\d{1,7})\.png")


class App:
    def __init__(self, store_path: Optional[Path] = None):
        self.in_final = legs_module.final_fids()
        self.reload()
        self.store = Store(store_path, widths=corridors_module.STEPS, models=tuple(self.bands.paths))
        self.read_inputs()
        self.reroute = Reroute(self.after_routing)

    def read_inputs(self) -> None:
        """The consensus and the experts, from the newest backups."""
        inputs = inputs_module.load()
        eff = {cid: inputs_module.effective(inputs, c) for cid, c in inputs.corridors.items()}
        kind = {cid: inputs_module.work_kind(eff[cid], inputs, c) if c.meeting else None
                for cid, c in inputs.corridors.items()}
        self.inputs, self.eff, self.kind = inputs, eff, kind
        n = sum(1 for k in kind.values() if k == "konsensus")
        print(f"konsensus {inputs.sources['consensus']}, validering {inputs.sources['validation']}")
        print(f"{len(inputs.corridors)} korridorer, {n} med arbeid fra konsensus, "
              f"{sum(1 for k in kind.values() if k == 'ekspert')} med bare ekspertmerknad")

    def refresh(self) -> dict[str, Any]:
        """New backups from the live consensus and validation apps, then read
        them (backend/fresh.py)."""
        said = fresh_module.fetch()
        self.read_inputs()
        return {"sources": self.inputs.sources, "said": said}

    def reload(self) -> dict[str, Any]:
        """tours.gpkg, the models' bands and which routes are fresh, read
        again - after an edit in ArcGIS (the edited tours then wait for
        routing) and after adjust_app/scripts/route.sh has routed them."""
        bands = Bands()
        fresh = legs_module.Fresh.read(bands)
        self.bands, self.fresh = bands, fresh
        return {"tours": len(fresh.tours),
                "fresh": {m: len(f) for m, f in fresh.by_model.items() if m in legs_module.ROUND2_MODELS}}

    def after_routing(self) -> None:
        """When Rut på nytt has ended: the final set and the routes, read again."""
        self.in_final = legs_module.final_fids()
        self.reload()

    def next(self, cid: int) -> dict[str, Any]:
        """Round 2 for one corridor: the plan, each leg's choice, and why it needs looking at."""
        row = self.store.get(cid)
        p = legs_module.plan(cid, row, self.inputs.corridors[cid], self.fresh, self.in_final)
        for g in p["groups"]:
            for l in g["legs"]:
                l["choice"] = legs_module.choice(row, l)
        return {**p, "attention": legs_module.attention(p, row)}

    def new_ids(self) -> dict[int, int]:
        """A split's tour 2 -> its provisional id: after the highest id now,
        in corridor order (as adjust_app.plan gives them)."""
        out, next_id = {}, max(self.inputs.corridors) + 1
        for cid in sorted(self.store.rows):
            if cid in self.inputs.corridors and (self.store.get(cid) or {}).get("split")                     and not (self.store.get(cid) or {}).get("remove"):
                out[cid] = next_id
                next_id += 1
        return out

    def merged_summary(self, cid: int) -> Optional[dict[str, Any]]:
        """What the last merge of this corridor found (backend/merge.py's
        json), without merging again - for the list. None if never merged."""
        names = [f"{cid:04d}"] + ([f"{self.new_ids()[cid]:04d}"] if cid in self.new_ids() else [])
        found = [merge_module.OUT / f"{n}.json" for n in names]
        if not any(f.is_file() for f in found):
            return None
        problems = []
        for f in found:
            if f.is_file():
                problems += json.loads(f.read_text(encoding="utf-8")).get("problems", [])
        return {"ok": not problems, "problems": problems}

    def merged(self, cid: int) -> dict[str, Any]:
        """The corridor built from its chosen legs - one entry per corridor it
        becomes - and the checks on each."""
        if cid not in self.inputs.corridors:
            raise KeyError(f"ingen korridor {cid}")
        p = self.next(cid)
        out = []
        for g in p["groups"]:
            gid = g["id"] if g["id"] is not None else self.new_ids().get(cid)
            legs = [{"fid": l["fid"], **l["choice"]} for l in g["legs"]]
            result = merge_module.merge(self.bands, self.fresh.tours, legs, f"{gid:04d}",
                                        now_tif=corridors_module.FINAL / "corridors" / f"{cid:04d}.tif")
            out.append({"n": g["n"], "id": gid, "provisional": g["id"] is None, **result})
        return {"corridor": cid, "action": p["action"], "groups": out}

    def orphans(self) -> list[int]:
        """Tours in tours.gpkg that no corridor has now or will have."""
        named = set(self.in_final)
        for cid in self.store.rows:
            if cid in self.inputs.corridors:
                named |= {l["fid"] for g in self.next(cid)["groups"] for l in g["legs"]}
        return sorted(set(self.fresh.tours) - named)

    # --- payloads --------------------------------------------------------------

    def session(self) -> dict[str, Any]:
        rows = []
        for cid, c in sorted(self.inputs.corridors.items()):
            eff = self.eff[cid]
            rows.append({
                "id": cid, "region": c.region, "meeting": c.meeting, "bbox": c.bbox,
                "kind": self.kind[cid],
                "parts": [self._part(p) for p in c.parts],
                "consensus": {k: eff[k] for k in ("kast", "sub", "how", "size", "sizeSplit",
                                                  "midpoint", "endpoint", "split", "other", "remove")}
                | {"hasNote": bool(eff["note"])},
                "plan": self.store.get(cid),
                "done": done(self.store.get(cid)),
                "next": {k: v for k, v in self.next(cid).items() if k in ("action", "attention", "warnings")},
                "merged": self.merged_summary(cid),
            })
        return {
            "sources": self.inputs.sources,
            "freshMissing": fresh_module.missing(),
            "meetings": [{"id": m["id"], "label": m["label"], "experts": m["experts"]}
                         for m in self.inputs.meetings],
            "widths": self.bands.steps(),
            "models": [{"name": n, "label": l} for n, l in self.bands.labels.items()],
            "corridors": rows,
            "round2Models": list(legs_module.ROUND2_MODELS),
            "orphans": self.orphans(),
        }

    def corridor(self, cid: int) -> dict[str, Any]:
        c = self.inputs.corridors.get(cid)
        if c is None:
            raise KeyError(f"ingen korridor {cid}")
        return {
            "id": cid, "region": c.region, "meeting": c.meeting, "lengthM": c.length_m,
            "consensus": self.eff[cid],
            "experts": inputs_module.expert_cards(self.inputs, c),
            "parts": [{**self._part(p), "models": self.fresh.models(p.fid)} for p in c.parts],
            "plan": self.store.get(cid),
            "next": self.next(cid),
        }

    def final(self, cid: int) -> dict[str, Any]:
        _, bounds = self.bands.final(cid)
        return {"png": f"/png/final/{cid}.png", "bounds": bounds}

    @staticmethod
    def _part(p) -> dict[str, Any]:
        return {"fid": p.fid, "model": p.model, "width": corridors_module.NAME_PCT.get(p.width)}

    def band(self, fid: int, model: str, pct: float) -> dict[str, Any]:
        _, bounds = self.bands.band(model, pct, fid)
        return {"png": f"/png/band/{model}/{pct:g}/{fid}.png", "bounds": bounds}

    def plan(self, body: dict[str, Any]) -> dict[str, Any]:
        cid = int(body["corridor"])
        if cid not in self.inputs.corridors:
            raise KeyError(f"ingen korridor {cid}")
        patch = body.get("patch")
        row = self.store.update(cid, patch)
        if isinstance(patch, dict) and patch.get("legsDone") is True:
            # Remember where the legs were, to see a later ArcGIS edit.
            p = legs_module.plan(cid, row, self.inputs.corridors[cid], self.fresh, self.in_final)
            row = self.store.update(cid, {"legsSeen": {
                str(l["fid"]): legs_module.place(self.fresh.tours[l["fid"]])
                for g in p["groups"] for l in g["legs"] if l["fid"] in self.fresh.tours}})
        return {"corridor": cid, "plan": row, "next": self.next(cid)}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app: App

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _send(self, status: int, body: bytes, content_type: str, cache: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "max-age=3600" if cache else "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload: Any, status: int = 200) -> None:
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _file(self, path: Path, content_type: str, cache: bool = False) -> None:
        if not path.is_file():
            self._send(404, b"", content_type)
            return
        self._send(200, path.read_bytes(), content_type, cache)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        try:
            url = urlparse(self.path)
            path = url.path
            if path == "/health":
                return self._json({"ok": True})
            if path == "/api/session":
                return self._json(self.app.session())
            if path == "/api/route":
                return self._json(self.app.reroute.status())
            if m := CORRIDOR.fullmatch(path):
                return self._json(self.app.corridor(int(m.group(1))))
            if m := FINAL.fullmatch(path):
                return self._json(self.app.final(int(m.group(1))))
            if path == "/api/band":
                q = parse_qs(url.query)
                return self._json(self.app.band(int(q["fid"][0]), q["model"][0], float(q["pct"][0])))
            if m := MERGED.fullmatch(path):
                return self._json(self.app.merged(int(m.group(1))))
            if m := MERGED_PNG.fullmatch(path):
                return self._file(merge_module.OUT / f"{m.group(1)}.png", "image/png")
            if m := FINAL_PNG.fullmatch(path):
                png, _ = self.app.bands.final(int(m.group(1)))
                return self._file(png, "image/png")
            if m := BAND_PNG.fullmatch(path):
                png, _ = self.app.bands.band(m.group(1), float(m.group(2)), int(m.group(3)))
                return self._file(png, "image/png")
            if path == "/tiles/tracks/index.json":
                return self._file(TRACKS / "index.json", "application/json")
            if m := TILE.fullmatch(path):
                z, x, y = m.groups()
                return self._file(TRACKS / z / x / f"{y}.png", "image/png", cache=True)
            self._json({"error": f"ingenting på {path}"}, 404)
        except KeyError as problem:
            self._json({"error": str(problem).strip("'\"")}, 404)
        except LookupError as problem:      # a width only routing can make
            self._json({"error": str(problem)}, 409)
        except ValueError as problem:
            self._json({"error": str(problem)}, 400)
        except Exception as problem:  # noqa: BLE001
            traceback.print_exc()
            self._json({"error": f"{type(problem).__name__}: {problem}"}, 500)

    def do_POST(self) -> None:  # noqa: N802
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                raise ValueError("ugyldig forespørsel")
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if urlparse(self.path).path == "/api/plan":
                return self._json(self.app.plan(body))
            if urlparse(self.path).path == "/api/reload":
                return self._json(self.app.reload())
            if urlparse(self.path).path == "/api/refresh":
                return self._json(self.app.refresh())
            if urlparse(self.path).path == "/api/route":
                return self._json(self.app.reroute.start())
            self._json({"error": "ukjent adresse"}, 404)
        except (KeyError, ValueError) as problem:
            self._json({"error": str(problem).strip("'\"")}, 400)
        except Exception as problem:  # noqa: BLE001
            traceback.print_exc()
            self._json({"error": f"{type(problem).__name__}: {problem}"}, 500)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="adjust_app.backend.server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8793)
    parser.add_argument("--store", type=Path, help="another adjust.json, e.g. for trying things")
    args = parser.parse_args(argv)
    try:
        sys.stdout.reconfigure(line_buffering=True, encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    app = App(args.store)
    handler = type("BoundHandler", (Handler,), {"app": app})
    server = ThreadingHTTPServer((args.host, args.port), handler)
    server.daemon_threads = True
    print(f"Korridorjustering API på http://{args.host}:{args.port}/   (Ctrl-C stopper)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

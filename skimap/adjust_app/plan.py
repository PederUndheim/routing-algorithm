r"""Everything Korridorjustering decided, as one file a rebuild can read.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m adjust_app.plan
        -> data/adjust/plan.json, and a summary on screen

Writes nothing else; corridors_final is not touched. The rebuild that reads
this - writing each corridor in place under its id, gaps for the removed, new
ids at the end for a split's tour 2 - is a later step (see README).

plan.json:

    corridors   one entry per corridor that changes (keep is left out):
                  id, region, action (update / reroute / split / remove),
                  attention (why it still needs looking at, or null),
                  warnings,
                  class: review (the final set's colour now), consensus
                         {kast, sub, how}, own {kast, sub} set in the app -
                         for the class decision later, not applied here
                  build: per corridor it becomes (two for a split) -
                         id (null: a new id, given at the rebuild),
                         provisionalId, splitClass for a split's tour,
                         legs: fid, status (uendret / flyttet / ny),
                               model, width (slack %), widthSource (disk /
                               cut / wide = routed by route_wide / routing =
                               not made yet), file (the band on disk, or the
                               standard band it is cut from)
    newIds      provisional: a split's tour 2, after the highest id now, in
                corridor order
    removed     the ids that become gaps
    orphans     tours in tours.gpkg in no corridor, now or planned
    counts
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from skimap import paths

from .backend import corridors as corridors_module
from .backend.server import App

OUT = paths.DATA / "adjust" / "plan.json"


def _review_colour() -> dict[int, str]:
    colours: dict[int, set[str]] = {}
    with open(paths.DATA / "corridors_final" / "id_map.csv", encoding="utf-8-sig") as handle:
        for r in csv.DictReader(handle):
            if r.get("corridor_id"):
                colours.setdefault(int(r["corridor_id"]), set()).add(r["colour"])
    return {cid: "/".join(sorted(c)) for cid, c in colours.items()}


def build(app: App) -> dict[str, Any]:
    review = _review_colour()
    next_id = max(app.inputs.corridors) + 1
    out: list[dict[str, Any]] = []
    new_ids: list[dict[str, Any]] = []
    for cid in sorted(app.store.rows):
        corridor = app.inputs.corridors.get(cid)
        if corridor is None:
            continue
        row = app.store.get(cid)
        p = app.next(cid)
        if p["action"] == "keep":
            continue
        eff = app.eff[cid]
        built = []
        for g in p["groups"]:
            entry: dict[str, Any] = {"id": g["id"], "legs": []}
            if p["action"] == "split":
                n = g["n"]
                own = row.get(f"split{n}Kast")
                entry["splitClass"] = {"tour": n, "where": eff.get(f"split{n}Where", ""),
                                       "consensus": {"kast": eff.get(f"split{n}Kast"), "sub": eff.get(f"split{n}Sub")},
                                       "own": {"kast": own, "sub": row.get(f"split{n}Sub")} if own else None}
                if g["id"] is None:
                    entry["provisionalId"] = next_id
                    new_ids.append({"id": next_id, "from": cid, "tour": n})
                    next_id += 1
            for l in g["legs"]:
                c = l["choice"]
                file = _file(app, c["model"], c["width"], l["fid"])
                source = corridors_module.source_of(c["width"])
                if source == "routing" and file:
                    source = "wide"
                entry["legs"].append({
                    "fid": l["fid"], "status": l["status"], "model": c["model"], "width": c["width"],
                    "widthSource": source, "file": file,
                })
            built.append(entry)
        out.append({
            "id": cid, "region": corridor.region, "action": p["action"], "attention": p["attention"],
            "warnings": p["warnings"],
            "class": {"review": review.get(cid), "consensus": {"kast": eff["kast"], "sub": eff["sub"], "how": eff["how"]},
                      "own": {"kast": row["kast"], "sub": row["sub"]} if row.get("kast") else None},
            "build": built,
            "note": row.get("note", ""),
        })
    counts = Counter(c["action"] for c in out)
    return {
        "made": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "store": str(app.store.path),
        "sources": app.inputs.sources,
        "counts": {"actions": dict(counts),
                   "attention": dict(Counter(c["attention"] for c in out if c["attention"]))},
        "removed": [c["id"] for c in out if c["action"] == "remove"],
        "newIds": new_ids,
        "orphans": app.orphans(),
        "corridors": out,
    }


def _file(app: App, model: Optional[str], pct: float, fid: int) -> Optional[str]:
    if model is None or model not in app.bands.paths:
        return None
    if corridors_module.source_of(pct) == "routing":
        tif = app.bands.wide.get(model, {}).get(pct, {}).get(fid)
    else:
        width = corridors_module.ON_DISK.get(pct, corridors_module.STANDARD)
        tif = app.bands.paths[model][width].get(fid)
    return str(tif.relative_to(paths.DATA)).replace("\\", "/") if tif else None


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="adjust_app.plan")
    parser.add_argument("--store", type=Path, help="another adjust.json")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    result = build(App(args.store))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(args.out)
    print("handling:", result["counts"]["actions"])
    print("trenger arbeid:", result["counts"]["attention"] or "ingen")
    print("fjernes:", result["removed"], " nye id-er:", [(n["id"], n["from"]) for n in result["newIds"]])
    print("turer uten korridor:", result["orphans"])
    for c in result["corridors"]:
        for w in c["warnings"]:
            print(f"  {c['id']}: {w}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

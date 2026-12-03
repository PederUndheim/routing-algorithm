r"""Every re-routed or split corridor's legs, also in the model the corridor was
built with when that is none of the models every tour is routed in (user,
2026-12-02: corridor 36 was more_tracks_10_walk, so its new legs get that
option too). route_all.sh runs it after the plan.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m adjust_app.route_own [--dry-run]

The corridor's model is the one in corridors_final/id_map.csv (each part's).
Which corridors: data/adjust/plan.json, action reroute or split, whose legs
are not yet marked done (Leggene er ferdige). A
track_variants model goes through route_models (with the 25-50 % bands), a lab
model through route_lab. Both resume, so a run with nothing new is quick.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from typing import Optional

from adjust_app.route_models import DATA, _step
from skimap.corridor_review import models as models_module

# Routed for every tour (route.sh) or for their own corridors (route_models
# --routed): nothing to add for these. Names as in the review config.
EVERY = {"forest_1_2", "forest_1_2_walk", "baseline", "no_tracks", "forest_1_2_road", "forest_1_2_road_walk"}


def wanted() -> dict[str, set[int]]:
    """model folder -> the corridors to route in it."""
    plan = json.loads((DATA / "adjust" / "plan.json").read_text(encoding="utf-8"))
    # Still in the loop: legs not yet marked done in Justering (adjust.json).
    rows = json.loads((DATA / "adjust" / "adjust.json").read_text(encoding="utf-8"))["rows"]
    rerouted = {c["id"] for c in plan["corridors"] if c["action"] in ("reroute", "split")
                and not (rows.get(str(c["id"])) or {}).get("legsDone")}
    built_with: dict[int, set[str]] = defaultdict(set)
    with open(DATA / "corridors_final" / "id_map.csv", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row.get("corridor_id"):
                built_with[int(row["corridor_id"])].add(row["model"])
    folder = {m.name: m.routes.parent for m in models_module.load().models}
    out: dict[str, set[int]] = defaultdict(set)
    for cid in rerouted:
        for model in built_with.get(cid, set()) - EVERY:
            if model in folder:
                out[str(folder[model].relative_to(DATA / "test"))].add(cid)
            else:
                print(f"korridor {cid}: modellen {model} finnes ikke i review-configen, hoppes over")
    return out


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="adjust_app.route_own")
    parser.add_argument("--dry-run", action="store_true", help="only say what would be routed")
    args = parser.parse_args(argv)
    rc = 0
    for where, cids in sorted(wanted().items()):
        kind, model = where.replace("\\", "/").split("/", 1)
        ids = [str(c) for c in sorted(cids)]
        print(f"{model}: korridor {' '.join(ids)}")
        if args.dry_run:
            continue
        if kind == "track_variants":
            rc |= _step(f"own_{model}", ["adjust_app.route_models", "--models", model,
                                         "--corridor", *ids, "--wide"])
        else:
            rc |= _step(f"own_{model}", ["adjust_app.route_lab", model, "--corridor", *ids])
    return rc


if __name__ == "__main__":
    sys.exit(main())

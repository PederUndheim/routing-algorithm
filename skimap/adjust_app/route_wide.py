r"""Bands wider than standard (25, 35, 40, 50 %) for the legs of round 2.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m adjust_app.route_wide forest_1_2
        -> data/adjust/ruting/wide/forest_1_2/corridors_w25 ... corridors_w50

A band wider than standard cannot be cut from the standard one - it reaches
cells the standard band does not - so it has to come from routing. This
routes the tours again through the model's own surface and settings
(track_variants' profile, as `track_variants route` does), with the wide
widths in place of narrow/wide for this run only, into a folder of its own:
the model's folder and its routes are not touched. The router widens its
window until the widest band no longer reaches the edge (routing.route_one),
so a 50 % band is not cut off by the box.

Which tours: every leg of a re-routed or split corridor, and any other leg
whose chosen width only routing can make - from data/adjust/plan.json
(run `-m adjust_app.plan` first). Resumable; a tour moved in tours.gpkg since
is dropped and routed again (routing.prune_stale against the whole tour file).

The model names are track_variants' (baseline_no_edge is the review's
`baseline`).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1] / "data" / "adjust"
OUT = ROOT / "ruting" / "wide"
PLAN = ROOT / "plan.json"

# slack and max_gap in proportion, as config.CORRIDOR_WIDTHS and
# adjust_app.backend.corridors do (standard 20 % / 300).
WIDE = {f"w{p}": {"slack": p / 100, "max_gap": 300.0 * p / 20} for p in (25, 35, 40, 50)}


def wanted(plan_path: Path = PLAN) -> list[int]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    fids = set()
    for c in plan["corridors"]:
        for b in c["build"]:
            for leg in b["legs"]:
                if c["action"] in ("reroute", "split") or leg["widthSource"] == "routing":
                    fids.add(int(leg["fid"]))
    return sorted(fids)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="adjust_app.route_wide")
    parser.add_argument("model", help="track_variants name, e.g. forest_1_2, baseline_no_edge")
    parser.add_argument("--fid", type=int, action="append", help="only these tours")
    args = parser.parse_args(argv)

    from skimap import track_variants as tv
    v = tv._activate(args.model)          # the profile goes in before config is read
    from skimap import config, routing, tours as tours_module
    tv._live(v)

    config.CORRIDOR_WIDTHS.clear()
    config.CORRIDOR_WIDTHS.update(WIDE)
    out = OUT / args.model
    out.mkdir(parents=True, exist_ok=True)

    every = tours_module.read_tours()
    routing.prune_stale(every, out / "routes.gpkg", out / "corridors")
    fids = set(args.fid or wanted())
    subset = sorted((t for t in every if t.fid in fids), key=lambda t: t.fid)
    missing = fids - {t.fid for t in subset}
    if missing:
        print(f"not in tours.gpkg: {sorted(missing)}")
    print(f"{args.model}: {len(subset)} tours, widths {', '.join(WIDE)}")
    results = routing.run_batch(subset, out_dir=out, prune=False, merge=False,
                                surface=tv.national_surface(v), cost_raster=v.cost_raster,
                                mapset=f"adjw_{args.model}")
    failed = [r for r in results if not r.ok]
    for r in failed:
        print(f"FAILED {r.tour.fid}: {r.error}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

r"""Route only the tours of the corridors you name, in a model nobody routed for
every tour - forest_1_2_road and forest_1_2_road_walk by default (2026-12-01).

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m adjust_app.route_models --corridor 398 412
    ... --fid 1425                       tours by id as well (or only)
    ... --wide                           also the 25/35/40/50 % bands (route_wide)
    ... --models forest_1_2_road         one model only
    ... --routed                         every corridor with a leg already routed
                                         in the models: all its legs (route_all.sh)

route.sh / route_all.sh route every stale tour of their models; for these two
that would be every tour, so they are left out there and routed here instead.
A tour deleted or moved in tours.gpkg since its road route is dropped first
(routing.prune_stale against the whole tour file, as route_wide does) and,
if still wanted, routed again.

A corridor's tours are read from every place that knows them: the final set
(data/adjust/final/korridorer.csv, a split's new id included), the build plan
(data/adjust/plan.json - run `-m adjust_app.plan` first if the corridor was
edited since) and corridors_final/id_map.csv. Each model runs in its own GRASS
mapset, in parallel; then the 5 % bands are cut as route.sh does. Resumable: a
tour already routed in a model is skipped. Then Les inn turer og ruter in
Justering, and the model is offered for those legs.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
LOG = DATA / "adjust" / "ruting" / "logs"
MODELS = ("forest_1_2_road", "forest_1_2_road_walk")


def _ids(text: str) -> list[int]:
    return [int(t) for t in str(text or "").replace(",", " ").split() if t.isdigit()]


def corridor_tours(cids: Optional[set[int]] = None) -> dict[int, set[int]]:
    """corridor id -> its tours, from the final set, the plan and id_map.csv
    (None: every corridor any of them knows)."""
    out: dict[int, set[int]] = defaultdict(set)
    final = DATA / "adjust" / "final" / "korridorer.csv"
    if final.is_file():
        with open(final, encoding="utf-8-sig") as handle:
            for row in csv.DictReader(handle, delimiter=";"):
                for key in ("id", "ny_id"):
                    for cid in _ids(row.get(key)):
                        out[cid].update(_ids(row["turer"]))
    plan = DATA / "adjust" / "plan.json"
    if plan.is_file():
        for c in json.loads(plan.read_text(encoding="utf-8"))["corridors"]:
            for b in c.get("build", []):
                for cid in {c["id"], b.get("id")} - {None}:
                    out[cid].update(int(leg["fid"]) for leg in b["legs"])
    with open(DATA / "corridors_final" / "id_map.csv", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            if row.get("corridor_id"):
                out[int(row["corridor_id"])].add(int(row["tour_fid"]))
    if cids is None:
        return dict(out)
    return {cid: out.get(cid, set()) for cid in cids}


def _routed(model: str) -> set[int]:
    """Tours with a corridor on disk in the model."""
    folder = DATA / "test" / "track_variants" / model / "corridors"
    return {int(p.name.split("_")[0]) for p in folder.glob("*.tif") if p.name.split("_")[0].isdigit()}


def prune(model: str, tours: list) -> None:
    """Drop the model's routes of tours deleted or moved in tours.gpkg."""
    from skimap import routing
    root = DATA / "test" / "track_variants" / model
    dropped = routing.prune_stale(tours, root / "routes.gpkg", root / "corridors")
    if dropped:
        print(f"{model}: fjernet utdaterte ruter for {' '.join(map(str, sorted(dropped)))}")


def _step(name: str, args: list[str]) -> int:
    """One python -m step, logged as route.sh logs (progress.log beside it)."""
    LOG.mkdir(parents=True, exist_ok=True)
    stamp = lambda: time.strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    with open(LOG / "progress.log", "a", encoding="utf-8") as p:
        p.write(f"{stamp()} START {name}\n")
    with open(LOG / f"{name}.log", "w", encoding="utf-8") as out:
        rc = subprocess.call([sys.executable, "-m", *args], cwd=ROOT, stdout=out,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    with open(LOG / "progress.log", "a", encoding="utf-8") as p:
        p.write(f"{stamp()} END   {name} rc={rc}\n")
    print(f"{name}: rc={rc}  (log {LOG / f'{name}.log'})")
    return rc


def run_model(model: str, fids: list[int], wide: bool) -> int:
    fid_args = [a for f in fids for a in ("--fid", str(f))]
    rc = _step(f"route_{model}", ["skimap.track_variants", "route", model, *fid_args,
                                  "--no-merge", "--mapset", f"adj_{model}"])
    if rc:
        return rc
    rc = _step(f"bands_{model}", ["skimap.corridor_bands", "derive",
                                  f"data/test/track_variants/{model}", "--width", "very_narrow"])
    if rc or not wide:
        return rc
    return _step(f"wide_{model}", ["adjust_app.route_wide", model, *fid_args])


def _wait_for_lock():
    """One route_models at a time (two runs would share mapsets and
    routes.gpkg). An OS lock, so a killed run frees it."""
    LOG.mkdir(parents=True, exist_ok=True)
    handle = open(LOG / "route_models.lock", "a+")
    try:
        import msvcrt
    except ImportError:          # not Windows: no lock
        return handle
    said = False
    while True:
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            return handle
        except OSError:
            if not said:
                print("venter på en annen ruting …", flush=True)
                said = True
            time.sleep(5)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="adjust_app.route_models")
    parser.add_argument("--corridor", nargs="+", type=int, default=[], help="corridor ids")
    parser.add_argument("--fid", nargs="+", type=int, default=[], help="tour ids")
    parser.add_argument("--models", nargs="+", default=list(MODELS))
    parser.add_argument("--wide", action="store_true", help="also route the 25-50 %% bands")
    parser.add_argument("--routed", action="store_true",
                        help="also every corridor with a leg already routed in the models")
    args = parser.parse_args(argv)

    from skimap import tours as tours_module
    lock = _wait_for_lock()  # noqa: F841 - held until the process ends
    every = tours_module.read_tours()
    cids = set(args.corridor)
    if args.routed:
        # Before pruning: a moved tour's dropped route still marks its corridor.
        started = set().union(*(_routed(m) for m in args.models))
        cids |= {cid for cid, fids in corridor_tours().items() if fids & started}
    for model in args.models:
        prune(model, every)
    by_corridor = corridor_tours(cids)
    for cid, fids in sorted(by_corridor.items()):
        print(f"korridor {cid}: turer {' '.join(map(str, sorted(fids))) or 'INGEN - finnes ikke?'}")
    # Only tours still in tours.gpkg (id_map.csv also knows deleted ones).
    exists = {t.fid for t in every}
    wanted = set(args.fid).union(*by_corridor.values())
    if wanted - exists:
        print(f"ikke i tours.gpkg, hoppes over: {' '.join(map(str, sorted(wanted - exists)))}")
    fids = sorted(wanted & exists)
    if not fids:
        print("ingen turer å rute")
        return 1
    print(f"{len(fids)} turer i {', '.join(args.models)}{' + brede' if args.wide else ''}")
    with ThreadPoolExecutor(len(args.models)) as pool:
        rcs = list(pool.map(lambda m: run_model(m, fids, args.wide), args.models))
    return max(rcs)


if __name__ == "__main__":
    sys.exit(main())

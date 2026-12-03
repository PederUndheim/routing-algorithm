r"""Overlap review cases: a subset of the corridors that share ground with an
easier one, for Overlappvalg (backend/server.py + frontend/).

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m overlap_app.build [--meeting m20261123] [--n 25] [--ids 1030]
        -> data/overlap_review/<meeting>/cases.json, png/<case>/

A case is one HARDER corridor of the meeting asked for (the first by default:
its corridors are finished; the second's are still purple) that overlaps at
least one easier one by MIN_OVERLAP_HA. Its window is that corridor plus a
margin, and every corridor reaching into the window takes part, as in the
national build. Purple corridors are never cases: their class is not decided,
so neither is how they should give way.

The subset is spread over how much of the harder corridor an easier one
covers, plus any --ids first. A case where the five presets all draw the same
is dropped and the next one taken. The presets are drawn here; any other
configuration the server draws when asked, into the same folder.

Re-running rewrites cases.json and the pictures; choices.json (the page's)
stays.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
from datetime import datetime, timezone
from typing import Any, Optional

import numpy as np

from skimap import overlap

from .backend import engine
from .backend.engine import MEETINGS, OUT, P, PRESETS, World, intersect

MARGIN_M = 400.0           # around the harder corridor
MAX_CELLS = 3000           # a window side past this is cut to the overlap
OVERLAP_PAD_M = 2000.0     # ...plus this around it
MIN_OVERLAP_HA = 1.0       # less than this under an easier corridor is a touch, not a case
MIN_DIFF_HA = 0.5          # presets closer than this on the corridor: nothing to choose


def _window(box, pad_m: float = 0.0) -> overlap.Window:
    """A lattice window over box (on a corridor's own lattice), grown by pad_m."""
    k = int(np.ceil(pad_m / P))
    return overlap.Window(box[0] - k * P, box[3] + k * P,
                          int(round((box[2] - box[0]) / P)) + 2 * k,
                          int(round((box[3] - box[1]) / P)) + 2 * k, P)


def candidates(world: World, only: set[int]) -> list[dict[str, Any]]:
    """Every decided corridor in `only` with at least MIN_OVERLAP_HA under an easier one."""
    out = []
    ids = sorted(world.tifs)
    for h in ids:
        line = world.lines[h]
        if h not in only or line.colour == overlap.PENDING:
            continue
        gentle = [g for g in ids if world.lines[g].severity < line.severity
                  and intersect(world.boxes[h], world.boxes[g])]
        if not gentle:
            continue
        win = _window(world.boxes[h])
        mine = overlap.read(win, world.tifs[h]) > 0.0
        under = np.zeros(win.shape, dtype=bool)
        partners, zone = [], None
        for g in gentle:
            both = mine & (overlap.read(win, world.tifs[g]) > 0.0)
            ha = float(both.sum()) * P * P / 1e4
            if ha < MIN_OVERLAP_HA:
                continue
            partners.append({"id": g, "colour": world.lines[g].colour, "ha": round(ha, 1)})
            under |= both
            rows, cols = np.nonzero(both)
            b = (win.x0 + cols.min() * P, win.y1 - (rows.max() + 1) * P,
                 win.x0 + (cols.max() + 1) * P, win.y1 - rows.min() * P)
            zone = b if zone is None else (min(zone[0], b[0]), min(zone[1], b[1]),
                                           max(zone[2], b[2]), max(zone[3], b[3]))
        if partners:
            out.append({"id": h, "colour": line.colour, "ha": round(float(mine.sum()) * P * P / 1e4, 1),
                        "under_ha": round(float(under.sum()) * P * P / 1e4, 1),
                        "share": round(float(under.sum()) / max(int(mine.sum()), 1), 3),
                        "partners": partners, "zone": zone})
    return out


def spread(cands: list[dict], n: int, seed: int) -> list[dict]:
    """Ordered so the first n are spread over the share covered by an easier corridor."""
    rng = random.Random(seed)
    pool = sorted(cands, key=lambda c: c["share"])
    out, taken, step = [], set(), len(pool) / max(n, 1)
    for i in range(min(n, len(pool))):
        lo = int(i * step)
        hi = max(int((i + 1) * step), lo + 1)
        c = pool[rng.randrange(lo, min(hi, len(pool)))]
        if c["id"] not in taken:
            out.append(c)
            taken.add(c["id"])
    rest = [c for c in pool if c["id"] not in taken]
    rng.shuffle(rest)
    return out + rest


def build_case(world: World, c: dict, meeting: str) -> Optional[dict]:
    h = c["id"]
    hb = box = world.boxes[h]
    if max(box[2] - box[0], box[3] - box[1]) / P > MAX_CELLS:
        z = c["zone"]
        cut = intersect(box, (z[0] - OVERLAP_PAD_M, z[1] - OVERLAP_PAD_M, z[2] + OVERLAP_PAD_M, z[3] + OVERLAP_PAD_M))
        box = (hb[0] + np.floor((cut[0] - hb[0]) / P) * P, hb[1] + np.floor((cut[1] - hb[1]) / P) * P,
               hb[0] + np.ceil((cut[2] - hb[0]) / P) * P, hb[1] + np.ceil((cut[3] - hb[1]) / P) * P)
    win = _window(box, MARGIN_M)
    window = [float(win.x0), float(win.y1), win.width, win.height]
    scene = world.scene(h, window)

    runs = {cfg.key: scene.run(cfg) for _, _, cfg, _ in PRESETS}
    stack = np.stack([sev for sev, _ in runs.values()])
    diff_ha = float(((stack != stack[0]).any(axis=0) & scene.mine).sum()) * P * P / 1e4
    if diff_ha < MIN_DIFF_HA:
        return None

    folder = engine.case_dir(meeting, h)
    folder.mkdir(parents=True, exist_ok=True)
    scene.draw_raw(folder / "raw.png")
    for _, _, cfg, _ in PRESETS:
        scene.draw(cfg, folder / f"{cfg.key}.png")
    (folder / "outlines.json").write_text(json.dumps(scene.outlines()), encoding="utf-8")

    return {"id": h, "colour": c["colour"], "ha": c["ha"], "under_ha": c["under_ha"], "share": c["share"],
            "partners": c["partners"], "diff_ha": round(diff_ha, 1),
            "own_ha": round(float(scene.own.sum()) * P * P / 1e4, 1),
            "others": sorted(f for f in scene.arrays if f != h),
            "window": window, "bbox": engine.bbox_wgs(win)}


def fill(world: World, meeting: str) -> int:
    """Draw every preset a built case does not have yet; the cases stay."""
    data = json.loads((OUT / meeting / "cases.json").read_text(encoding="utf-8"))
    for case in data["cases"]:
        folder = engine.case_dir(meeting, case["id"])
        missing = [cfg for _, _, cfg, _ in PRESETS if not (folder / f"{cfg.key}.json").is_file()]
        if not missing:
            continue
        scene = world.scene(case["id"], case["window"])
        for cfg in missing:
            m = scene.draw(cfg, folder / f"{cfg.key}.png")
            print(f"  {case['id']}: {cfg.key} keeps {m['kept_pct']} %", flush=True)
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--meeting", default=next(iter(MEETINGS)), choices=list(MEETINGS),
                    help="whose corridors are the cases (default the first meeting)")
    ap.add_argument("--n", type=int, default=25, help="how many cases (default 25)")
    ap.add_argument("--ids", default="", help="corridor ids to include first, comma separated")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--fill", action="store_true",
                    help="keep the cases as they are; only draw presets not drawn yet (after adding one)")
    args = ap.parse_args(argv)

    print("Reading the corridors, lines and weights ...", flush=True)
    world = World()
    if args.fill:
        return fill(world, args.meeting)
    for why in world.left_out:
        print(f"  left out {why}")
    only = {f for f in world.tifs if world.meetings.get(f) == args.meeting}
    print(f"{len(world.tifs)} corridors, {len(only)} from {args.meeting}; finding overlaps", flush=True)
    cands = candidates(world, only)
    print(f"{len(cands)} candidates")

    wanted = [int(x) for x in args.ids.split(",") if x.strip()]
    by_id = {c["id"]: c for c in cands}
    missing = [i for i in wanted if i not in by_id]
    if missing:
        print(f"  not candidates (not this meeting, or no overlap with an easier one): {missing}")
    order = [by_id[i] for i in wanted if i in by_id]
    target = max(args.n, len(order))
    order += [c for c in spread(cands, args.n, args.seed) if c["id"] not in set(wanted)]

    out = OUT / args.meeting
    if (out / "png").exists():
        shutil.rmtree(out / "png")
    cases, skipped = [], []
    for c in order:
        if len(cases) >= target:
            break
        case = build_case(world, c, args.meeting)
        if case is None:
            skipped.append(c["id"])
            continue
        cases.append(case)
        print(f"  {len(cases)}/{target}  {c['id']} ({c['colour']}, {c['share']:.0%} under easier, "
              f"presets differ on {case['diff_ha']} ha)", flush=True)

    out.mkdir(parents=True, exist_ok=True)
    (out / "cases.json").write_text(json.dumps({
        "made": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "meeting": args.meeting, "left_out": world.left_out,
        "candidates": len(cands), "skipped_same": skipped,
        "settings": {"min_overlap_ha": MIN_OVERLAP_HA, "min_diff_ha": MIN_DIFF_HA, "margin_m": MARGIN_M},
        "cases": cases}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {out / 'cases.json'}: {len(cases)} cases ({len(skipped)} skipped, every preset the same)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

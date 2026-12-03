r"""data/colored_corridors from the final set - the corridor map.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m adjust_app.final_map [--dry-run]
    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m app.corridor_tiles

Every corridor in data/adjust/final/ (final_set.py), with its id there - no
renumbering; gaps stay gaps and a split's tour 2 keeps its provisional id.

- Its shape from data/adjust/final (as Korridorjustering left it).
- Its class (user 2026-12-03, the final rule):
      a split's half: its own class only - set in Justering, else the
          meeting's for that half; the corridor's overall class is ignored
          (it was only set to get the corridor marked done),
      any other corridor: the class set in Justering, else the consensus
          (the meeting's, or the auto class).
  Never the review colour; a corridor with no class stops the run.
- A corridor from a meeting still to come (PENDING_MEETINGS, empty since both
  meetings are over): its shape unchanged from corridors_final, painted
  purple (overlap.PENDING), under every decided colour.

Overlaps go through overlap.write_classes as corridors_final.colored does. A
corridor whose shape is corridors_final's keeps that build's route line, so
those paint as before; a re-routed one uses its legs' lines from
korridorer.gpkg, run end to end.

Also writes data/colored_corridors/final_map.csv: id, colour and where each
came from, to check against.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import numpy as np
from osgeo import ogr

from skimap import overlap, paths

from .backend import inputs as inputs_module

ogr.UseExceptions()

FINAL = paths.DATA / "adjust" / "final"
CORRIDORS_FINAL_GPKG = paths.CORRIDORS_FINAL / "corridors_final.gpkg"
PENDING_MEETINGS: set[str] = set()   # both meetings held (23 and 30 Nov)


def colour_of(corridor: dict[str, Any], meeting: Optional[str]) -> tuple[str, str]:
    """(colour, where it came from) for one corridor of korridorer.json."""
    if meeting in PENDING_MEETINGS:
        return overlap.PENDING, f"venter på {meeting}"
    cls = corridor["class"]
    if corridor["status"] in ("delt-1", "delt-2"):
        split = cls.get("split") or {}
        found = (((split.get("own") or {}).get("kast"), "delt tur, satt i justering"),
                 ((split.get("consensus") or {}).get("kast"), "delt tur, konsensus"))
    else:
        found = (((cls.get("own") or {}).get("kast"), "satt i justering"),
                 ((cls.get("consensus") or {}).get("kast"),
                  f"konsensus ({(cls.get('consensus') or {}).get('how')})"))
    for kast, source in found:
        if kast:
            return kast, source
    raise SystemExit(f"corridor {corridor['id']} ({corridor['status']}): no class")


def _routes() -> dict[int, list[tuple[float, float]]]:
    """corridors_final's route line per corridor id."""
    out = {}
    ds = ogr.Open(str(CORRIDORS_FINAL_GPKG))
    for f in ds.GetLayerByName("routes"):
        out[f.GetField("corridor_id")] = f.GetGeometryRef().GetPoints()
    return out


def _legs() -> dict[int, list[list[tuple[float, float]]]]:
    """korridorer.gpkg's leg lines per final id, in tour order."""
    out: dict[int, list[tuple[int, list]]] = {}
    ds = ogr.Open(str(FINAL / "korridorer.gpkg"))
    for f in ds.GetLayerByName("legger"):
        out.setdefault(f.GetField("korridor"), []).append((f.GetField("tur"), f.GetGeometryRef().GetPoints()))
    return {cid: [pts for _, pts in sorted(legs)] for cid, legs in out.items()}


def _line(cid: int, colour: str, pieces: list[list[tuple[float, float]]]) -> overlap.Line:
    """One overlap.Line from one or more lines run end to end (stations continue)."""
    lines = [overlap.make_line(cid, colour, p) for p in pieces]
    station, points, offset = [], [], 0.0
    for line in lines:
        station.append(line.station + offset)
        points.append(line.points)
        offset += float(line.station[-1]) + float(overlap.config.OVERLAP["step_m"])
    return overlap.Line(cid, colour, np.concatenate(station), np.vstack(points))


def plan() -> tuple[dict[int, overlap.Line], dict[int, Path], list[dict[str, Any]]]:
    final = json.loads((FINAL / "korridorer.json").read_text(encoding="utf-8"))
    inputs = inputs_module.load()
    routes, legs = _routes(), _legs()
    lines: dict[int, overlap.Line] = {}
    tifs: dict[int, Path] = {}
    rows = []
    for c in final["corridors"]:
        cid = c["id"]
        meeting = inputs.corridors[c["from"]].meeting if c["from"] in inputs.corridors else None
        colour, source = colour_of(c, meeting)
        if meeting in PENDING_MEETINGS:
            # The meeting has not been: the shape as it was, whatever is planned for it.
            if c["madeFrom"] != "corridors_final" or c["from"] != cid:
                raise SystemExit(f"corridor {cid}: pending meeting but changed in Justering ({c['madeFrom']})")
            tif = paths.CORRIDORS_FINAL / "corridors" / f"{cid:04d}.tif"
        else:
            tif = FINAL / c["tif"]
        if c["madeFrom"] == "corridors_final" and c["from"] == cid:
            lines[cid] = overlap.make_line(cid, colour, routes[cid])
            line_from = "corridors_final"
        else:
            lines[cid] = _line(cid, colour, legs[cid])
            line_from = f"legger ({len(legs[cid])})"
        if not tif.is_file():
            raise SystemExit(f"corridor {cid}: no {tif}")
        tifs[cid] = tif
        rows.append({"id": cid, "fra_korridor": c["from"], "foreløpig_id": c["provisional"],
                     "møte": meeting or "", "status": c["status"], "farge": colour,
                     "farge_fra": source, "form_fra": str(tif.relative_to(paths.DATA)).replace("\\", "/"),
                     "linje_fra": line_from, "region": c["region"],
                     "turer": " ".join(str(t) for t in c["tours"])})
    return lines, tifs, rows


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=paths.COLORED_CORRIDORS)
    parser.add_argument("--dry-run", action="store_true", help="only count and write nothing")
    parser.add_argument("--fade-reach", type=float, default=None,
                        help="overlap.blend fade_reach_m: metres outside an easier band a shared "
                             "trail still cuts a harder one (default: everywhere, the classic rule)")
    args = parser.parse_args(argv)

    lines, tifs, rows = plan()
    print(f"{len(rows)} corridors: " + ", ".join(f"{k} {v}" for k, v in sorted(Counter(r["farge"] for r in rows).items())))
    for k, v in sorted(Counter(r["farge_fra"] for r in rows).items()):
        print(f"  {v:>4}  {k}")
    if args.dry_run:
        return 0

    written = overlap.write_classes(lines, tifs, args.out, fade_reach_m=args.fade_reach)
    for path in written.values():   # ArcGIS's cached statistics would be wrong now
        stale = path.with_name(path.name + ".aux.xml")
        if stale.exists():
            stale.unlink()
    with open(args.out / "final_map.csv", "w", encoding="utf-8-sig", newline="") as handle:
        w = csv.DictWriter(handle, fieldnames=list(rows[0]), delimiter=";")
        w.writeheader()
        w.writerows(rows)
    (args.out / "final_map.json").write_text(json.dumps({
        "made": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pending": sorted(PENDING_MEETINGS),
        "counts": Counter(r["farge"] for r in rows)}, indent=2), encoding="utf-8")
    print(f"-> {args.out} (+ final_map.csv)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

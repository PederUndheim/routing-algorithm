"""A corridor built from its legs, as the final set will have it, and whether
the result holds together.

Merging is corridors_final's: every leg's band on one grid, cell-wise max
(build.merge_rasters), so the merged band is each leg's band and nothing in
between is invented. Each leg's band is the one chosen in round 2 - on disk,
cut from the standard band, or routed wide (corridors.Bands.tif).

What is checked, per corridor the plan builds (two for a split):

    pieces      separate patches of band (8-connected). One is right; more
                means a leg does not reach the others
    junctions   every point where two legs meet (an end on an end, within
                chains.GAP_M) - how much of a 100 m circle round it the band
                covers, against the legs' own middles. Legs routed to a
                common point narrow towards it, so a corridor with a new
                midpoint has a waist there; a deep one reads as a bottleneck
    width step  the slack either side of a junction differing by 15 points
                or more (e.g. 10 % up to the col and 50 % on), which shows as
                a sudden jump in width - not counted when either leg is
                shorter than 400 m (start to end), where it does not show
    area        against the corridor as it is now

Written to data/adjust/sammenslatt/<id>.tif (a split's tour 2 under its
provisional id) with <id>.json beside it - a preview for the app and
ArcGIS, and what the in-place write can copy. corridors_final is not touched.
"""

from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any, Optional

import numpy as np
from osgeo import gdal
from scipy import ndimage

from skimap import config, paths
from skimap.corridor_review import render
from skimap.corridors_final import build as final_build
from skimap.corridors_final.chains import GAP_M

from . import corridors as corridors_module

gdal.UseExceptions()

OUT = paths.DATA / "adjust" / "sammenslatt"
NODATA = config.NODATA
JUNCTION_R = 100.0          # m, the circle a junction's cover is read in
WAIST = 0.5                 # cover below half the legs' own is a bottleneck
STEP = 15.0                 # points of slack across a junction that read as a jump
SHORT_M = 400.0             # ... unless one of the legs is shorter than this

_lock = threading.Lock()


def _signature(legs: list[dict[str, Any]], files: list[Path]) -> str:
    text = json.dumps([[l["fid"], l["model"], l["width"]] for l in legs]
                      + [[str(f), f.stat().st_mtime_ns] for f in files])
    return hashlib.sha1(text.encode()).hexdigest()


def _read(path: Path) -> tuple[np.ndarray, tuple]:
    ds = gdal.Open(str(path))
    values = ds.GetRasterBand(1).ReadAsArray().astype(np.float32)
    transform = ds.GetGeoTransform()
    ds = None
    return values, transform


def _disc_cover(inside: np.ndarray, transform: tuple, x: float, y: float, r: float = JUNCTION_R) -> float:
    """The share of a circle of radius r round (x, y) that is band."""
    px = transform[1]
    col = (x - transform[0]) / px
    row = (transform[3] - y) / -transform[5]
    n = int(np.ceil(r / px))
    rows, cols = np.ogrid[-n:n + 1, -n:n + 1]
    disc = rows ** 2 + cols ** 2 <= n ** 2
    r0, c0 = int(round(row)), int(round(col))
    hit = total = 0
    for dr, dc in zip(*np.nonzero(disc)):
        rr, cc = r0 + dr - n, c0 + dc - n
        total += 1
        if 0 <= rr < inside.shape[0] and 0 <= cc < inside.shape[1] and inside[rr, cc]:
            hit += 1
    return hit / total if total else 0.0


def _leg_mid_cover(tif: Path, tour) -> float:
    """The cover of the same circle at the leg's own middle - what a junction
    is compared with."""
    values, transform = _read(tif)
    mid = ((tour.start[0] + tour.end[0]) / 2, (tour.start[1] + tour.end[1]) / 2)
    return _disc_cover(values >= 0, transform, *mid)


def merge(bands: corridors_module.Bands, tours: dict, legs: list[dict[str, Any]],
          name: str, now_tif: Optional[Path] = None) -> dict[str, Any]:
    """Merge `legs` (each with fid, model, width) into OUT/<name>.tif and check
    it. Cached: done again only when a leg's choice or band file changes."""
    problems: list[str] = []
    missing = [l["fid"] for l in legs if not l.get("model")]
    if missing:
        return {"name": name, "ok": False, "problems": [f"tur {', '.join(map(str, missing))} har ingen modell"]}
    files = []
    for l in legs:
        try:
            files.append(bands.tif(l["model"], float(l["width"]), int(l["fid"])))
        except (KeyError, LookupError) as e:
            return {"name": name, "ok": False, "problems": [str(e).strip("'\"")]}

    tif, meta_path, png = OUT / f"{name}.tif", OUT / f"{name}.json", OUT / f"{name}.png"
    sig = _signature(legs, files)
    with _lock:
        if meta_path.is_file() and tif.is_file() and png.is_file():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("signature") == sig:
                return meta

        values, transform, projection = final_build.merge_rasters(files)
        OUT.mkdir(parents=True, exist_ok=True)
        final_build.write_tif(tif, values, transform, projection,
                              {"legs": json.dumps([[l["fid"], l["model"], l["width"]] for l in legs])},
                              f"korridor {name} (forhåndsvisning)")
        inside = values != NODATA
        _, pieces = ndimage.label(inside, structure=np.ones((3, 3)))
        if pieces > 1:
            problems.append(f"{pieces} adskilte deler - en legg henger ikke sammen med resten")

        # Where legs meet: an end of one within GAP_M of an end of another.
        ends = []
        for l, f in zip(legs, files):
            t = tours.get(int(l["fid"]))
            if t is not None:
                ends += [(int(l["fid"]), float(l["width"]), p, f, t) for p in (t.start, t.end)]
        junctions = []
        seen: set = set()
        for i, (fa, wa, pa, filea, ta) in enumerate(ends):
            for fb, wb, pb, fileb, tb in ends[i + 1:]:
                if fa == fb or ((pa[0] - pb[0]) ** 2 + (pa[1] - pb[1]) ** 2) ** 0.5 > GAP_M:
                    continue
                key = (round(pa[0] / GAP_M), round(pa[1] / GAP_M), frozenset((fa, fb)))
                if key in seen:
                    continue
                seen.add(key)
                cover = _disc_cover(inside, transform, *pa)
                own = min(_leg_mid_cover(filea, ta), _leg_mid_cover(fileb, tb)) or 1e-9
                j = {"tours": [fa, fb], "x": round(pa[0], 1), "y": round(pa[1], 1),
                     "cover": round(cover, 3), "legsCover": round(own, 3), "ratio": round(cover / own, 2),
                     "widths": [wa, wb]}
                junctions.append(j)
                if cover / own < WAIST:
                    problems.append(f"smal midje der tur {fa} og {fb} møtes "
                                    f"({cover:.0%} av sirkelen mot {own:.0%} midt på leggene)")
                # A short leg (a few hundred metres to a summit) changes nothing
                # you can see, whatever its width.
                if abs(wa - wb) >= STEP and min(ta.straight_km, tb.straight_km) * 1000 >= SHORT_M:
                    problems.append(f"bredden hopper fra {wa:g} til {wb:g} % der tur {fa} og {fb} møtes")
        # Legs whose ends touch no other leg's: fine for a single leg or
        # parallel variants that share both ends, flagged when the band says
        # they do not join either.
        area = float(inside.sum()) * abs(transform[1] * transform[5]) / 1e6
        before = None
        if now_tif is not None and now_tif.is_file():
            old, old_t = _read(now_tif)
            before = float((old != NODATA).sum()) * abs(old_t[1] * old_t[5]) / 1e6
        bounds = render.to_png(tif, png, colour=corridors_module.COLOUR)
        meta = {"name": name, "ok": not problems, "problems": problems, "pieces": int(pieces),
                "junctions": junctions, "areaKm2": round(area, 3),
                "beforeKm2": round(before, 3) if before is not None else None,
                "legs": [{"fid": l["fid"], "model": l["model"], "width": l["width"],
                          "file": str(f.relative_to(paths.DATA)).replace("\\", "/")} for l, f in zip(legs, files)],
                "tif": str(tif.relative_to(paths.DATA)).replace("\\", "/"),
                "png": f"/png/merged/{name}.png", "bounds": bounds, "signature": sig}
        meta_path.write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
        return meta

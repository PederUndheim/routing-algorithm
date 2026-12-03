r"""Every corridor built from legs, merged and checked, in one go.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m adjust_app.merge_all [--sheets]
        -> data/adjust/sammenslatt/<id>.tif/.png/.json  (as the app makes them)
           data/adjust/sammenslatt/report.json         every corridor's checks
           data/adjust/sammenslatt/sheets/*.png         with --sheets: each merged
                                                         corridor over hillshade, its
                                                         legs' route lines and the
                                                         corridor now, for looking at

Which corridors: every one the plan re-routes or splits, and any other with
more than one leg. Reads data/adjust/adjust.json as the app does; writes only
under data/adjust/sammenslatt.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Optional

import numpy as np
from osgeo import gdal, ogr

from skimap import paths, routing

from .backend import corridors as corridors_module
from .backend import merge as merge_module
from .backend.server import App

gdal.UseExceptions()
ogr.UseExceptions()

DEM = paths.DATA / "input" / "national" / "dem" / "dem.tif"
SHEETS = merge_module.OUT / "sheets"


def corridors_to_merge(app: App) -> list[int]:
    out = []
    for cid in sorted(app.store.rows):
        if cid not in app.inputs.corridors:
            continue
        p = app.next(cid)
        if p["action"] in ("reroute", "split") or (p["action"] != "remove"
                                                   and sum(len(g["legs"]) for g in p["groups"]) > 1):
            out.append(cid)
    return out


def _routes(app: App, legs: list[dict[str, Any]]) -> list[tuple[int, ogr.Geometry]]:
    """Each leg's route line from its model's routes.gpkg."""
    out = []
    by_model: dict[str, list[int]] = {}
    for l in legs:
        by_model.setdefault(l["model"], []).append(int(l["fid"]))
    for model, fids in by_model.items():
        ds = ogr.Open(str(app.bands.config.model(model).routes))
        layer = ds.GetLayerByName(routing.ROUTES_LAYER) or ds.GetLayer(0)
        for f in layer:
            if f.GetField("tour_fid") in fids and f.GetGeometryRef() is not None:
                out.append((int(f.GetField("tour_fid")), f.GetGeometryRef().Clone()))
        ds = None
    return out


def _hillshade(bounds: tuple[float, float, float, float]) -> tuple[np.ndarray, tuple]:
    w, s, e, n = bounds
    ds = gdal.Translate("", str(DEM), format="MEM", projWin=[w, n, e, s])
    shade = gdal.DEMProcessing("", ds, "hillshade", format="MEM", zFactor=1.5)
    return shade.GetRasterBand(1).ReadAsArray(), shade.GetGeoTransform()


def sheet(app: App, cid: int, result: dict[str, Any], out: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    groups = [g for g in result["groups"] if g.get("tif")]
    if not groups:
        return
    fig, axes = plt.subplots(1, len(groups) + 1, figsize=(6 * (len(groups) + 1), 6), squeeze=False)
    now = corridors_module.FINAL / "corridors" / f"{cid:04d}.tif"
    panels = [("nå", now, None)] + [(f"{'ny ' if g['provisional'] else ''}{g['id']}", paths.DATA / g["tif"], g)
                                     for g in groups]
    # One extent for all panels: the union of the rasters, padded.
    ext = None
    for _, tif, _ in panels:
        if not tif.is_file():
            continue
        ds = gdal.Open(str(tif))
        t = ds.GetGeoTransform()
        box = (t[0], t[3] + t[5] * ds.RasterYSize, t[0] + t[1] * ds.RasterXSize, t[3])
        ext = box if ext is None else (min(ext[0], box[0]), min(ext[1], box[1]), max(ext[2], box[2]), max(ext[3], box[3]))
        ds = None
    pad = 0.08 * max(ext[2] - ext[0], ext[3] - ext[1])
    ext = (ext[0] - pad, ext[1] - pad, ext[2] + pad, ext[3] + pad)
    shade, st = _hillshade(ext)
    shade_ext = (st[0], st[0] + st[1] * shade.shape[1], st[3] + st[5] * shade.shape[0], st[3])
    for ax, (title, tif, g) in zip(axes[0], panels):
        ax.imshow(shade, cmap="gray", extent=shade_ext, vmin=0, vmax=255)
        if tif.is_file():
            ds = gdal.Open(str(tif))
            v = ds.GetRasterBand(1).ReadAsArray().astype(float)
            t = ds.GetGeoTransform()
            v[v < 0] = np.nan
            ax.imshow(v, cmap="Blues", vmin=0, vmax=1, alpha=0.65, interpolation="nearest",
                      extent=(t[0], t[0] + t[1] * v.shape[1], t[3] + t[5] * v.shape[0], t[3]))
            ds = None
        if g is not None:
            for fid, line in _routes(app, g["legs"]):
                pts = np.array(line.GetPoints())
                ax.plot(pts[:, 0], pts[:, 1], lw=1.4, color="#d9302c")
                mid = pts[len(pts) // 2]
                ax.text(mid[0], mid[1], str(fid), fontsize=8, color="#7f1d1d",
                        bbox={"fc": "white", "ec": "none", "alpha": 0.7, "pad": 1})
            for j in g.get("junctions", []):
                ax.add_patch(plt.Circle((j["x"], j["y"]), merge_module.JUNCTION_R, fill=False,
                                        ec="#f59e0b" if j["ratio"] >= merge_module.WAIST else "#dc2626", lw=1.5))
            legs = ", ".join(f"{l['fid']} {l['model']} {l['width']:g}%" for l in g["legs"])
            title += f"  ·  {g['areaKm2']:.2f} km²\n{legs}"
            if g["problems"]:
                title += "\n" + "\n".join(g["problems"])
        ax.set_title(title, fontsize=8, loc="left")
        ax.set_xlim(ext[0], ext[2])
        ax.set_ylim(ext[1], ext[3])
        ax.set_xticks([])
        ax.set_yticks([])
    fig.suptitle(f"Korridor {cid}", fontsize=11)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=90)
    plt.close(fig)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="adjust_app.merge_all")
    parser.add_argument("--store", type=Path)
    parser.add_argument("--sheets", action="store_true", help="also a picture per corridor")
    parser.add_argument("--only", type=int, action="append")
    args = parser.parse_args(argv)
    app = App(args.store)
    report = []
    for cid in args.only or corridors_to_merge(app):
        result = app.merged(cid)
        report.append(result)
        for g in result["groups"]:
            flag = "ok " if g.get("ok") else "!! "
            print(f"{flag}{cid} -> {g['id']}{' (ny)' if g['provisional'] else ''}: "
                  f"{g.get('areaKm2', '-')} km² (før {g.get('beforeKm2', '-')}), "
                  f"{g.get('pieces', '-')} del(er)" + "".join(f"\n     {p}" for p in g.get("problems", [])))
        if args.sheets:
            sheet(app, cid, result, SHEETS / f"{cid:04d}.png")
    (merge_module.OUT / "report.json").write_text(
        json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    bad = sum(1 for r in report for g in r["groups"] if not g.get("ok"))
    print(f"{len(report)} korridorer, {bad} med merknader -> {merge_module.OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

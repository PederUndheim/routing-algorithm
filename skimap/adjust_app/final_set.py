r"""The whole final corridor set as Korridorjustering leaves it, in one folder.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m adjust_app.final_set
        -> data/adjust/final/

Every corridor that is to be in the final set - the unchanged ones, the ones
with a new width, model or class, the re-routed ones, both halves of a split -
with the tour(s) it is made of and how each tour is set (model, width, which
band file), what it is merged into, and the class information for the class
decision later. And what is not in it: the removed corridors and tours in no
corridor. Re-run after any change in the app; it rewrites the folder.

    corridors/<id>.tif   the corridor itself, ready: a copy of corridors_final's
                         where nothing about its shape changed, else the merged
                         legs (data/adjust/sammenslatt) or the one leg's band
    korridorer.json      everything, per corridor (below)
    korridorer.csv       one row per corridor
    legger.csv           one row per tour in a corridor
    korridorer.gpkg      layer `legger`: each tour's route line with the same
                         attributes, for ArcGIS
    LESMEG.txt           this, in short

Per corridor in korridorer.json:
    id             its id in the final set; a split's tour 2 has a provisional
                   new id (after the highest), `provisional: true`
    from           the corridor it comes from (its own id unless split)
    status         uendret / klasse (only the class set here) / bredde (same
                   tours, new width or model) / rutet (tours edited and routed
                   again) / delt-1, delt-2 (a split's two tours)
    region, tours  region (NVE) and the tour fids
    legs           per tour: fid, tour (uendret / flyttet / ny), model, width
                   (slack %), source (disk / cut / wide), band (file under
                   data/)
    tif            corridors/<id>.tif here, and madeFrom: corridors_final /
                   merged / band
    checks         what the merge found (merge.py), empty when fine
    class          review (the final set's colour now), consensus {kast, sub,
                   how}, own {kast, sub} set in the app, split {where, kast,
                   sub} for a split's tour - nothing decided here
    work           the consensus's follow-up and comment, and the app note
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from osgeo import ogr, osr

from skimap import paths, routing

from .backend import corridors as corridors_module
from .backend.server import App

ogr.UseExceptions()

OUT = paths.DATA / "adjust" / "final"
FINAL_TIFS = paths.DATA / "corridors_final" / "corridors"


def _rel(path: Optional[Path]) -> Optional[str]:
    return str(path.relative_to(paths.DATA)).replace("\\", "/") if path else None


def _id_map() -> dict[int, list[dict[str, str]]]:
    out: dict[int, list[dict[str, str]]] = {}
    with open(paths.DATA / "corridors_final" / "id_map.csv", encoding="utf-8-sig") as handle:
        for r in csv.DictReader(handle):
            if r.get("corridor_id"):
                out.setdefault(int(r["corridor_id"]), []).append(r)
    return out


def _leg_file(app: App, model: Optional[str], pct: float, fid: int) -> tuple[Optional[Path], str]:
    """The band a leg is built from, made now if it is a cut one."""
    source = corridors_module.source_of(pct)
    if model is None:
        return None, source
    try:
        return app.bands.tif(model, pct, fid), "wide" if source == "routing" else source
    except (KeyError, LookupError):
        return None, source


def build(app: App) -> dict[str, Any]:
    id_map = _id_map()
    new_ids = app.new_ids()
    corridors: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []

    for cid, corridor in sorted(app.inputs.corridors.items()):
        row = app.store.get(cid) or {}
        p = app.next(cid)
        eff = app.eff[cid]
        review = "/".join(sorted({r["colour"] for r in id_map.get(cid, [])}))
        work = {k: eff[k] for k in ("midpoint", "endpoint", "split", "other", "remove") if eff.get(k)}
        work |= {k: eff[k] for k in ("midpointWhere", "endpointWhere", "otherWhat", "note") if eff.get(k)}
        base_class = {"review": review, "consensus": {"kast": eff["kast"], "sub": eff["sub"], "how": eff["how"]},
                      "own": {"kast": row["kast"], "sub": row["sub"]} if row.get("kast") else None}
        if p["action"] == "remove":
            removed.append({"id": cid, "region": corridor.region, "tours": [x.fid for x in corridor.parts],
                            "class": base_class, "note": row.get("note", "")})
            continue

        shape_changed = row.get("width") is not None or bool(row.get("model")) or bool(row.get("legs"))
        merged = None
        if p["action"] in ("reroute", "split") or (shape_changed and sum(len(g["legs"]) for g in p["groups"]) > 1):
            merged = {g["n"]: g for g in app.merged(cid)["groups"]}

        for g in p["groups"]:
            gid = g["id"] if g["id"] is not None else new_ids.get(cid)
            legs, problems = [], []
            for l in g["legs"]:
                c = l["choice"]
                band, source = _leg_file(app, c["model"], float(c["width"]), l["fid"])
                if band is None:
                    problems.append(f"tur {l['fid']}: ingen band ({c['model'] or 'ingen modell'}, {c['width']:g} %)")
                legs.append({"fid": l["fid"], "tour": l["status"], "model": c["model"], "width": c["width"],
                             "source": source, "band": _rel(band)})
            if p["action"] == "keep" or (p["action"] == "update" and not shape_changed):
                status, made_from, tif = ("uendret" if p["action"] == "keep" else "klasse"), "corridors_final", FINAL_TIFS / f"{cid:04d}.tif"
            elif merged is not None:
                m = merged.get(g["n"], {})
                problems += m.get("problems", [])
                status = {"reroute": "rutet", "split": f"delt-{g['n']}"}.get(p["action"], "bredde")
                made_from, tif = "merged", (paths.DATA / m["tif"]) if m.get("tif") else None
            else:
                status, made_from = "bredde", "band"
                tif = paths.DATA / legs[0]["band"] if legs and legs[0]["band"] else None
            klass = dict(base_class)
            if p["action"] == "split":
                n = g["n"]
                own = row.get(f"split{n}Kast")
                klass["split"] = {"tour": n, "where": eff.get(f"split{n}Where", ""),
                                  "consensus": {"kast": eff.get(f"split{n}Kast"), "sub": eff.get(f"split{n}Sub")},
                                  "own": {"kast": own, "sub": row.get(f"split{n}Sub")} if own else None}
            corridors.append({
                "id": gid, "provisional": g["id"] is None, "from": cid, "status": status,
                "region": corridor.region, "tours": [l["fid"] for l in legs], "legs": legs,
                "source": tif, "madeFrom": made_from, "checks": problems + p["warnings"],
                "class": klass, "work": work, "note": row.get("note", ""),
            })

    in_set = {f for c in corridors for f in c["tours"]}
    orphans = sorted(set(app.fresh.tours) - in_set)
    return {"corridors": corridors, "removed": removed, "orphans": orphans}


def _kast(c: Optional[dict]) -> str:
    if not c or not c.get("kast"):
        return ""
    return c["kast"] + {-1: "-", 0: "", 1: "+"}.get(int(c.get("sub") or 0), "")


def write(app: App, result: dict[str, Any], out: Path = OUT) -> None:
    tif_dir = out / "corridors"
    if tif_dir.is_dir():
        shutil.rmtree(tif_dir)
    tif_dir.mkdir(parents=True)
    missing = []
    for c in result["corridors"]:
        src = c.pop("source")
        if src is not None and Path(src).is_file():
            shutil.copy2(src, tif_dir / f"{c['id']:04d}.tif")
            c["tif"] = f"corridors/{c['id']:04d}.tif"
            c["madeFromFile"] = _rel(Path(src))
        else:
            c["tif"] = None
            missing.append(c["id"])

    counts = Counter(c["status"] for c in result["corridors"])
    body = {
        "made": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": {**app.inputs.sources, "adjust": str(app.store.path)},
        "counts": {"corridors": len(result["corridors"]), **counts, "removed": len(result["removed"]),
                   "withChecks": sum(1 for c in result["corridors"] if c["checks"]), "noTif": missing},
        **result,
    }
    (out / "korridorer.json").write_text(json.dumps(body, indent=1, ensure_ascii=False), encoding="utf-8")

    with open(out / "korridorer.csv", "w", encoding="utf-8-sig", newline="") as handle:
        w = csv.writer(handle, delimiter=";")
        w.writerow(["id", "ny_id", "fra_korridor", "status", "region", "turer", "modeller", "bredder_pst", "tif",
                    "laget_fra", "klasse_review", "klasse_konsensus", "konsensus_hvordan", "klasse_satt_her",
                    "klasse_delt_tur", "merknader", "notat"])
        for c in result["corridors"]:
            split = c["class"].get("split")
            w.writerow([c["id"], "ja" if c["provisional"] else "", c["from"], c["status"], c["region"],
                        " ".join(map(str, c["tours"])), " ".join(l["model"] or "-" for l in c["legs"]),
                        " ".join(f"{l['width']:g}" for l in c["legs"]), c["tif"] or "", c["madeFrom"],
                        c["class"]["review"], _kast(c["class"]["consensus"]), c["class"]["consensus"]["how"],
                        _kast(c["class"]["own"]),
                        (_kast(split["own"]) or _kast(split["consensus"])) if split else "",
                        " | ".join(c["checks"]), c["note"]])
    with open(out / "legger.csv", "w", encoding="utf-8-sig", newline="") as handle:
        w = csv.writer(handle, delimiter=";")
        w.writerow(["korridor", "tur", "tur_status", "modell", "bredde_pst", "kilde", "bandfil"])
        for c in result["corridors"]:
            for l in c["legs"]:
                w.writerow([c["id"], l["fid"], l["tour"], l["model"] or "", f"{l['width']:g}", l["source"], l["band"] or ""])

    _gpkg(app, result, out / "korridorer.gpkg")
    (out / "LESMEG.txt").write_text(__doc__.split("\n\n", 1)[1], encoding="utf-8")
    print(f"{len(result['corridors'])} korridorer ({dict(counts)}), {len(result['removed'])} fjernet, "
          f"{body['counts']['withChecks']} med merknader, uten tif: {missing or 'ingen'}; "
          f"turer uten korridor: {result['orphans']} -> {out}")


def _gpkg(app: App, result: dict[str, Any], path: Path) -> None:
    """Each leg's route line, from the model it is set to."""
    lines: dict[str, dict[int, ogr.Geometry]] = {}
    srs = None
    for model in {l["model"] for c in result["corridors"] for l in c["legs"] if l["model"]}:
        ds = ogr.Open(str(app.bands.config.model(model).routes))
        layer = ds.GetLayerByName(routing.ROUTES_LAYER) or ds.GetLayer(0)
        srs = srs or layer.GetSpatialRef().Clone()
        lines[model] = {int(f.GetField("tour_fid")): f.GetGeometryRef().Clone()
                        for f in layer if f.GetField("tour_fid") is not None and f.GetGeometryRef() is not None}
        ds = None
    if path.exists():
        ogr.GetDriverByName("GPKG").DeleteDataSource(str(path))
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(str(path))
    layer = ds.CreateLayer("legger", srs or osr.SpatialReference(), ogr.wkbLineString)
    for name, kind in (("korridor", ogr.OFTInteger), ("ny_id", ogr.OFTInteger), ("fra_korridor", ogr.OFTInteger),
                       ("status", ogr.OFTString), ("region", ogr.OFTString), ("tur", ogr.OFTInteger),
                       ("tur_status", ogr.OFTString), ("modell", ogr.OFTString), ("bredde_pst", ogr.OFTReal),
                       ("kilde", ogr.OFTString), ("tif", ogr.OFTString), ("merknader", ogr.OFTString)):
        layer.CreateField(ogr.FieldDefn(name, kind))
    ds.StartTransaction()
    for c in result["corridors"]:
        for l in c["legs"]:
            f = ogr.Feature(layer.GetLayerDefn())
            for k, v in (("korridor", c["id"]), ("ny_id", int(c["provisional"])), ("fra_korridor", c["from"]),
                         ("status", c["status"]), ("region", c["region"]), ("tur", l["fid"]),
                         ("tur_status", l["tour"]), ("modell", l["model"] or ""), ("bredde_pst", l["width"]),
                         ("kilde", l["source"]), ("tif", c["tif"] or ""), ("merknader", " | ".join(c["checks"]))):
                f.SetField(k, v)
            g = lines.get(l["model"] or "", {}).get(l["fid"])
            if g is not None:
                g = g.Clone()
                g.FlattenTo2D()
                f.SetGeometry(g)
            layer.CreateFeature(f)
    ds.CommitTransaction()
    ds = None


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="adjust_app.final_set")
    parser.add_argument("--store", type=Path)
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    app = App(args.store)
    args.out.mkdir(parents=True, exist_ok=True)
    write(app, build(app), args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""The corridors the validation tours test, gathered beside the tracks.

Each tour assigned in uphill_working gets its primary corridor (see
validation_stats.py) in two versions, one folder each under
data/validation_data/corridors/:

    chosen/            the final corridor - its models, its widths - copied
                       from the final set after Korridorjustering
                       (data/adjust/final, see final_corridors.py; until
                       2026-12-03 data/corridors_final as the review left it)
    no_tracks_narrow/  the same tour(s) routed over the surface with no
                       track reduction, narrow band. The one to score
                       against the tracks: the chosen models were pulled
                       toward these very tracks, so scoring them is circular

A file is named by the tour, then the corridor: 01_kyrkjetaket_c0502.tif.
Beside each tif is a .lyrx with data/styles_arcgis/blue.lyrx's symbology
pointed at it - a raster cannot carry its own in ArcGIS, so add the .lyrx
(several at once is fine) rather than the tif to get it styled.
A corridor merged from several old tours gets their no-track pieces merged
the way corridors_final merges them (cell-wise max). index.csv lists every
tour with its corridor, colour, old tour fids and both files.

A few tours climb two final corridors that are one corridor to them, a shared
start and two ends: see JOINED (a pair the final set has since merged is
skipped: 145 is a leg of 144 there). Those get both, merged cell-wise max in both
versions and named by both: 81_rasletinden_c0846_0845.tif. This is for the
validation only; corridors_final and its IDs stay as they are.

Run from skimap/ after assigning more tours; both folders are rewritten
whole, so close them in ArcGIS first:

    python -m corridor_validation.validation_corridors
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import geopandas as gpd
import pandas as pd
import shapely

from corridor_validation.up_down_tracks import VALIDATION
from corridor_validation import final_corridors
from corridor_validation.validation_stats import load_tours, per_tour
from skimap import paths, routing
from skimap.corridors_final.build import merge_rasters, write_tif

NO_TRACKS = paths.DATA / "test" / "track_variants" / "no_tracks" / "corridors_narrow"
OUT = VALIDATION / "corridors"
CHOSEN, NO_TRACKS_OUT = "chosen", "no_tracks_narrow"
STYLE = paths.STYLES / "blue.lyrx"
JOINED = {144: (145,), 846: (845,)}     # a tour's primary corridor -> the ones that are one with it


def joined(corridor_ids) -> dict[int, tuple[int, ...]]:
    """JOINED for the pairs that are all still corridors."""
    ids = set(corridor_ids)
    return {p: o for p, o in JOINED.items() if p in ids and ids.issuperset(o)}


def join_corridors(corridors: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """`corridors` with each JOINED corridor folded into its primary: one
    footprint, and comma-joined columns the way a merged corridor has them."""
    out = corridors.set_index("corridor_id")
    pairs = joined(out.index)
    for primary, others in pairs.items():
        ids = [primary, *others]
        out.at[primary, "geometry"] = shapely.union_all(out.geometry.loc[ids].values)
        for column in ("tour_fids", "models", "widths"):
            out.at[primary, column] = ",".join(out[column].loc[ids].astype(str))
    return out.drop([c for others in pairs.values() for c in others]).reset_index()


def file_stem(tour_id: int, name: str, corridor_ids: list[int]) -> str:
    ascii_name = name.translate(str.maketrans({"æ": "ae", "ø": "o", "å": "a", "Æ": "Ae", "Ø": "O", "Å": "A"}))
    return f"{tour_id:02d}_{routing.slug(ascii_name)}_c{'_'.join(f'{c:04d}' for c in corridor_ids)}"


def write_lyrx(style: dict, target: Path) -> None:
    """`style` pointed at `target`, saved beside it as <stem>.lyrx."""
    doc = json.loads(json.dumps(style))
    layer = doc["layerDefinitions"][0]
    layer["name"] = target.stem
    layer["uRI"] = f"CIMPATH=Map/{target.stem}.json"
    doc["layers"] = [layer["uRI"]]
    layer["dataConnection"]["workspaceConnectionString"] = "DATABASE=."
    layer["dataConnection"]["dataset"] = target.name
    target.with_suffix(".lyrx").write_text(json.dumps(doc, indent=2), encoding="utf-8")


def no_track_pieces(fids: list[int]) -> tuple[list[Path], list[int]]:
    """The no-track narrow corridor of each old tour fid, and the fids with none."""
    found, missing = [], []
    for fid in fids:
        hits = sorted(NO_TRACKS.glob(f"{fid:03d}_*.tif"))
        if hits:
            found.append(hits[0])
        else:
            missing.append(fid)
    return found, missing


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m corridor_validation.validation_corridors",
                                     description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=OUT, help=f"folder to write (default {OUT})")
    args = parser.parse_args()

    legs = load_tours()
    regions = final_corridors.load("regions")
    corridors = final_corridors.load("corridors", columns=[
        "corridor_id", "region", "colour", "tour_fids", "models", "widths"])
    pairs = joined(corridors.corridor_id)
    corridors = join_corridors(corridors)
    tours, _ = per_tour(legs, regions, corridors.drop(columns=["tour_fids", "models", "widths"]))
    tours = tours[tours.corridor.notna()].join(
        corridors.drop(columns="geometry").set_index("corridor_id")[["tour_fids", "models", "widths"]],
        on="corridor")

    style = json.loads(STYLE.read_text(encoding="utf-8-sig"))     # Pro writes a BOM
    folders = {}
    for sub in (CHOSEN, NO_TRACKS_OUT):
        folders[sub] = args.out / sub
        try:
            if folders[sub].exists():
                shutil.rmtree(folders[sub])
        except PermissionError:
            raise SystemExit(f"{folders[sub]} is in use (open in ArcGIS?); close it and run again")
        folders[sub].mkdir(parents=True)

    rows = []
    for tour_id, tour in tours.iterrows():
        corridor_id = int(tour.corridor)
        corridor_ids = [corridor_id, *pairs.get(corridor_id, ())]
        stem = file_stem(tour_id, tour["name"], corridor_ids)
        fids = [int(f) for f in str(tour.tour_fids).split(",")]

        chosen = folders[CHOSEN] / f"{stem}.tif"
        if len(corridor_ids) == 1:
            shutil.copy2(final_corridors.tif_path(corridor_id), chosen)
        else:
            values, transform, projection = merge_rasters([final_corridors.tif_path(c) for c in corridor_ids])
            tags = {"tour_id": str(tour_id), "tour_name": tour["name"], "corridor_ids": ",".join(map(str, corridor_ids)),
                    "tour_fids": tour.tour_fids}
            write_tif(chosen, values, transform, projection, tags, f"corridors {corridor_ids} joined")
        write_lyrx(style, chosen)

        pieces, missing = no_track_pieces(fids)
        no_track = folders[NO_TRACKS_OUT] / f"{stem}.tif"
        if missing:
            print(f"  TOUR_ID {tour_id}: no no-track narrow corridor for old tour(s) {missing}")
        if pieces:
            values, transform, projection = merge_rasters(pieces)
            tags = {"tour_id": str(tour_id), "tour_name": tour["name"], "corridor_id": str(corridor_id),
                    "tour_fids": tour.tour_fids, "variant": "no_tracks", "width": "narrow",
                    "pieces": ",".join(p.name for p in pieces)}
            write_tif(no_track, values, transform, projection, tags,
                      f"corridor {corridor_id}, no track reduction, narrow")
            write_lyrx(style, no_track)

        rows.append({"TOUR_ID": tour_id, "TOUR_NAME": tour["name"], "region": tour.region,
                     "corridor_id": corridor_id, "joined_corridors": ",".join(map(str, corridor_ids[1:])),
                     "colour": tour.colour, "share_inside": round(tour.share_inside, 3),
                     "tour_fids": tour.tour_fids, "chosen_model": tour.models, "chosen_width": tour.widths,
                     "chosen_tif": f"{CHOSEN}/{chosen.name}",
                     "no_tracks_tif": f"{NO_TRACKS_OUT}/{no_track.name}" if pieces else "",
                     "missing_no_tracks_fids": ",".join(map(str, missing))})

    index = args.out / "index.csv"
    pd.DataFrame(rows).to_csv(index, index=False, encoding="utf-8-sig")
    print(f"{len(rows)} tours: {sum(r['no_tracks_tif'] != '' for r in rows)} with a no-track corridor")
    print(f"{args.out}\n  {CHOSEN}/  {NO_TRACKS_OUT}/  index.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

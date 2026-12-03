"""The final corridor set (data/adjust/final) in the shape the validation reads.

Until 2026-12-03 the validation read data/corridors_final/corridors_final.gpkg,
the corridors as the review left them. The final set is what came out of
Korridorjustering after both consensus meetings: new widths and models,
re-routed and split tours, removed corridors (1011 left, ids kept, gaps
kept, split tour 2s 1028-1035). It has no footprint layer, so this builds one:

    corridors  corridor_id, region, colour (the final map's class, from
               data/colored_corridors/final_map.csv), tour_fids, models,
               widths ("10%", comma-joined per leg the way a merged
               corridor's are), length_m (route), geometry = where the tif
               has data, as corridors_final's footprints are
    routes     corridor_id, the legs' route lines (korridorer.gpkg legger)

Both are cached in data/validation_data/final_corridors.gpkg and rebuilt when
korridorer.json or final_map.csv is newer. NVE regions still come from
corridors_final.gpkg: the final set keeps those region names.
"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from osgeo import gdal

from corridor_validation.up_down_tracks import VALIDATION
from skimap import paths
from skimap.corridors_final.build import footprint

gdal.UseExceptions()

FINAL = paths.DATA / "adjust" / "final"
FINAL_JSON = FINAL / "korridorer.json"
FINAL_LEGS = FINAL / "korridorer.gpkg"
FINAL_MAP = paths.DATA / "colored_corridors" / "final_map.csv"
REGIONS = paths.DATA / "corridors_final" / "corridors_final.gpkg"     # layer regions
CACHE = VALIDATION / "final_corridors.gpkg"


def width_label(pct: float) -> str:
    return f"{pct:g}%"


def tif_path(corridor_id: int) -> Path:
    return FINAL / "corridors" / f"{corridor_id:04d}.tif"


def _footprint(path: Path) -> shapely.Geometry:
    ds = gdal.Open(str(path))
    values = ds.GetRasterBand(1).ReadAsArray()
    return shapely.make_valid(shapely.from_wkb(bytes(footprint(values, ds.GetGeoTransform(),
                                                               ds.GetProjection()).ExportToWkb())))


def _build() -> None:
    final = json.loads(FINAL_JSON.read_text(encoding="utf-8"))["corridors"]
    classes = pd.read_csv(FINAL_MAP, sep=";", encoding="utf-8-sig").set_index("id").farge
    legs = gpd.read_file(FINAL_LEGS, layer="legger", columns=["korridor"])
    lines = legs.groupby("korridor").geometry.apply(lambda g: shapely.line_merge(shapely.union_all(g.values)))
    crs = legs.crs

    rows = []
    for c in final:
        cid = int(c["id"])
        rows.append({
            "corridor_id": cid,
            "region": c["region"],
            "colour": classes[cid],
            "tour_fids": ",".join(str(leg["fid"]) for leg in c["legs"]),
            "models": ",".join(leg["model"] for leg in c["legs"]),
            "widths": ",".join(width_label(leg["width"]) for leg in c["legs"]),
            "length_m": float(lines[cid].length) if cid in lines.index else np.nan,
            "geometry": _footprint(FINAL / c["tif"]),
        })
    corridors = gpd.GeoDataFrame(rows, crs=crs).sort_values("corridor_id")
    routes = gpd.GeoDataFrame({"corridor_id": lines.index.astype(int)}, geometry=lines.values, crs=crs)
    CACHE.unlink(missing_ok=True)
    corridors.to_file(CACHE, layer="corridors")
    routes.to_file(CACHE, layer="routes")
    print(f"{CACHE.name}: {len(corridors)} final corridors, footprints from their tifs")


def _fresh() -> bool:
    return CACHE.exists() and CACHE.stat().st_mtime > max(FINAL_JSON.stat().st_mtime, FINAL_MAP.stat().st_mtime)


def load(layer: str = "corridors", columns: list[str] | None = None) -> gpd.GeoDataFrame:
    """The final set's `corridors` (footprints) or `routes`, built if stale."""
    if layer == "regions":
        return gpd.read_file(REGIONS, layer="regions")
    if not _fresh():
        _build()
    return gpd.read_file(CACHE, layer=layer, columns=columns)


if __name__ == "__main__":
    _build()

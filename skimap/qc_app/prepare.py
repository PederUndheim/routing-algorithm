r"""The static data the quality check app reads: the corridors as they stand now.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m qc_app.prepare

Writes:

    frontend/public/corridors/index.json     every corridor: id, region, class, image bounds
    frontend/public/corridors/NNNN.png       the corridor, drawn in its class colour
    frontend/public/corridors/outlines.json  each corridor's outline, for the big map
    frontend/public/corridors/regions.json   NVE's forecast regions: borders and where to put the name
    frontend/public/tiles/{z}/{x}/{y}.png    all of them as map tiles, as the skimap app draws them
    backend/corridors.json                   id -> class, so the API can check feedback

`--tiles-only` rebuilds just the tiles, `--regions-only` just regions.json,
`--no-tiles` everything but the tiles.

## Which corridors, which class

The final set (2026-12-03, both consensus meetings through Justering):
every corridor of data/adjust/final (adjust_app.final_set), with its id
there, its shape from there and its class by adjust_app.final_map's rule (a
split's half: its own class; otherwise set in Justering > the consensus).

A meeting still in final_map.PENDING_MEETINGS (empty now) would give the
shape unchanged from corridors_final and the class the consensus has now.

Only the main class (green / blue / red / black): the check is on the class,
not the step within it.

Re-run after a new Justering round or final_set, then push.

## The pictures

Drawn as the corridor review drew them (render.to_png), with each class's own
.lyrx (data/styles_arcgis): same breaks, same alpha ramp fading to nothing at
the band's edge. The outline is where that ramp becomes visible (score above
the first break), simplified to OUTLINE_SIMPLIFY_M. The corridor window
shows one corridor alone, from its picture.

## The tiles

The big map draws every corridor from map tiles (app.corridor_tiles), at
one opacity as one layer, so two corridors that overlap do not blend.
What the user asked for (2026-12-02): where corridors overlap, "only want
the easiest to be over, but not cut the underlying". So each class raster
is just the strongest of that class's corridors in each cell - no
overlap.write_classes, which fades a harder corridor along an easier one
and gives each cell one class - and the tiles stack the classes easiest on
top (TILE_ORDER). The rasters go to QC_RASTERS, this app's own, never
data/colored_corridors.
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path
from typing import Any

import numpy as np
from osgeo import gdal, ogr, osr

from adjust_app import final_map
from adjust_app.backend import inputs as inputs_module
from app import corridor_tiles
from skimap import overlap, paths
from skimap.corridor_review import render
from skimap.corridors_final import regions as regions_module

gdal.UseExceptions()
ogr.UseExceptions()

HERE = Path(__file__).resolve().parent
OUT = HERE / "frontend" / "public"
TILES = OUT / "tiles"
BACKEND_FILE = HERE / "backend" / "corridors.json"
FINAL = paths.DATA / "adjust" / "final"
FINAL_TIFS = paths.CORRIDORS_FINAL / "corridors"
QC_RASTERS = paths.DATA / "qc" / "colored_corridors"

CLASSES = ("green", "blue", "red", "black")
TILE_ORDER = ("black", "red", "blue", "green")   # bottom to top: the easiest over
MAX_PIXELS = 2048            # the validation app's limit
OUTLINE_THRESHOLD = 0.05     # the lyrx's first break: below it the band is transparent
OUTLINE_SIMPLIFY_M = 15.0
OUTLINE_DECIMALS = 5         # ~1 m
REGION_SIMPLIFY_M = 100.0    # a border drawn over the whole country


def corridors() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Every corridor of the final set: id, region, class and which tif draws it."""
    final = json.loads((FINAL / "korridorer.json").read_text(encoding="utf-8"))
    inputs = inputs_module.load()
    out = []
    for c in final["corridors"]:
        origin = inputs.corridors.get(c["from"])
        meeting = origin.meeting if origin else None
        if meeting in final_map.PENDING_MEETINGS:
            kast, source = inputs_module.effective(inputs, origin)["kast"], f"konsensus ({meeting})"
            tif = FINAL_TIFS / f"{c['id']:04d}.tif"
        else:
            kast, source = final_map.colour_of(c, meeting)
            tif = FINAL / c["tif"] if c.get("tif") else None
        if tif is None or not tif.is_file():
            # The final set could not build its shape (e.g. legs without a band):
            # the corridor as it was until Justering gets to it.
            fallback = FINAL_TIFS / f"{c['from']:04d}.tif"
            print(f"  {c['id']}: no tif in the final set, drawn from {fallback.name}")
            tif = fallback
        if kast not in CLASSES:
            raise SystemExit(f"corridor {c['id']}: no class ({source})")
        out.append({"id": c["id"], "region": c["region"], "kast": kast, "source": source, "tif": tif})
    return out, inputs.sources


def _png(tif: Path, png: Path, style: tuple[np.ndarray, np.ndarray]) -> dict:
    """The corridor in its class's colours (render.to_png, at MAX_PIXELS). Returns WGS84 bounds."""
    warped = gdal.Warp("", str(tif), format="MEM",
                       dstSRS=f"EPSG:{render.WEBMERCATOR_EPSG}", resampleAlg="bilinear")
    longest = max(warped.RasterXSize, warped.RasterYSize)
    if longest > MAX_PIXELS:
        scale = MAX_PIXELS / longest
        warped = gdal.Translate("", warped, format="MEM", resampleAlg="bilinear",
                                width=max(1, int(warped.RasterXSize * scale)),
                                height=max(1, int(warped.RasterYSize * scale)))
    band = warped.GetRasterBand(1)
    scores = band.ReadAsArray().astype(np.float64)
    inside = np.isfinite(scores) & (scores > 0.0)
    nodata = band.GetNoDataValue()
    if nodata is not None:
        inside &= ~np.isclose(scores, nodata)
    bounds, colours = style
    classes = np.clip(np.searchsorted(bounds, np.clip(scores, 0.0, 1.0), side="left"), 0, len(bounds) - 1)
    rgba = colours[classes]
    rgba[~inside] = 0
    render._write_rgba(png, rgba)
    return render._bounds_wgs84(warped)


def _outline(tif: Path) -> dict | None:
    """Where the corridor shows, as a GeoJSON geometry in WGS84."""
    source = gdal.Open(str(tif))
    band = source.GetRasterBand(1)
    scores = band.ReadAsArray().astype(np.float64)
    nodata = band.GetNoDataValue()
    mask = np.isfinite(scores) & (scores > OUTLINE_THRESHOLD)
    if nodata is not None:
        mask &= ~np.isclose(scores, nodata)
    if not mask.any():
        return None

    raster = gdal.GetDriverByName("MEM").Create("", source.RasterXSize, source.RasterYSize, 1, gdal.GDT_Byte)
    raster.SetGeoTransform(source.GetGeoTransform())
    raster.SetProjection(source.GetProjection())
    raster.GetRasterBand(1).WriteArray(mask.astype(np.uint8))
    srs = osr.SpatialReference(wkt=source.GetProjection())
    store = gdal.GetDriverByName("MEM").Create("", 0, 0, 0, gdal.GDT_Unknown)   # kept: the layer dies with it
    layer = store.CreateLayer("o", srs=srs)
    layer.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
    gdal.Polygonize(raster.GetRasterBand(1), raster.GetRasterBand(1), layer, 0)

    union = ogr.Geometry(ogr.wkbMultiPolygon)
    for feature in layer:
        if feature.GetField("v") == 1:
            union.AddGeometry(feature.GetGeometryRef().Clone())
    shape = union.UnionCascaded().SimplifyPreserveTopology(OUTLINE_SIMPLIFY_M)

    wgs84 = osr.SpatialReference()
    wgs84.ImportFromEPSG(4326)
    wgs84.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    shape.Transform(osr.CoordinateTransformation(srs, wgs84))
    geometry = json.loads(shape.ExportToJson())

    def rounded(value):
        if isinstance(value, (int, float)):
            return round(value, OUTLINE_DECIMALS)
        return [rounded(v) for v in value]

    return {"type": geometry["type"], "coordinates": rounded(geometry["coordinates"])}


def _rounded(value):
    if isinstance(value, (int, float)):
        return round(value, OUTLINE_DECIMALS)
    return [_rounded(v) for v in value]


def write_regions(target: Path) -> None:
    """NVE's forecast regions (the ones the corridors were sorted by,
    corridors_final.regions): each border simplified to REGION_SIMPLIFY_M,
    and a point inside it for the name, in WGS84."""
    wgs84 = osr.SpatialReference()
    wgs84.ImportFromEPSG(4326)
    wgs84.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    utm = osr.SpatialReference()
    utm.ImportFromEPSG(25833)
    utm.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    to_wgs84 = osr.CoordinateTransformation(utm, wgs84)

    features = []
    for region in regions_module.load(paths.FORECAST_REGIONS):
        shape = region.geometry
        if shape is None:
            continue
        label = shape.PointOnSurface()
        shape = shape.SimplifyPreserveTopology(REGION_SIMPLIFY_M)
        for g in (shape, label):
            g.Transform(to_wgs84)
        geometry = json.loads(shape.ExportToJson())
        features.append({"type": "Feature",
                         "properties": {"name": region.name, "label": _rounded([label.GetX(), label.GetY()])},
                         "geometry": {"type": geometry["type"], "coordinates": _rounded(geometry["coordinates"])}})
    target.mkdir(parents=True, exist_ok=True)
    (target / "regions.json").write_text(json.dumps(
        {"type": "FeatureCollection", "features": features}, separators=(",", ":"), ensure_ascii=False),
        encoding="utf-8")
    print(f"regions.json: {len(features)} regions, {(target / 'regions.json').stat().st_size / 1e3:.0f} kB")


def class_rasters(rows: list[dict[str, Any]]) -> None:
    """corridors_<class>.tif in QC_RASTERS: in each cell, the strongest of
    that class's corridors. Nothing faded or cut - see "The tiles".

    Written the way overlap.write_classes writes its rasters (one sparse
    country-wide GTiff per class, block by block, on the corridors' shared
    lattice), with its helpers; only what goes in a cell differs.
    """
    p = float(overlap.config.PIXEL_SIZE)
    boxes = {r["id"]: overlap.extent(r["tif"]) for r in rows}
    minx = min(b[0] for b in boxes.values())
    maxx = max(b[2] for b in boxes.values())
    miny = min(b[1] for b in boxes.values())
    maxy = max(b[3] for b in boxes.values())
    width, height = int(round((maxx - minx) / p)), int(round((maxy - miny) / p))
    size = overlap.TILE_CELLS

    blocks: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for r in rows:
        x0, y0, x1, y1 = boxes[r["id"]]
        c0, c1 = int(round((x0 - minx) / p)), int(round((x1 - minx) / p))
        r0, r1 = int(round((maxy - y1) / p)), int(round((maxy - y0) / p))
        for ty in range(r0 // size, (r1 - 1) // size + 1):
            for tx in range(c0 // size, (c1 - 1) // size + 1):
                blocks.setdefault((ty, tx), []).append(r)

    QC_RASTERS.mkdir(parents=True, exist_ok=True)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(overlap.config.CRS_EPSG)
    outputs = {}
    for colour in CLASSES:
        tmp = QC_RASTERS / f"corridors_{colour}.tmp.tif"
        ds = gdal.GetDriverByName("GTiff").Create(str(tmp), width, height, 1, gdal.GDT_Float32,
                                                  options=overlap.RASTER_OPTIONS)
        ds.SetGeoTransform((minx, p, 0.0, maxy, 0.0, -p))
        ds.SetProjection(srs.ExportToWkt())
        ds.GetRasterBand(1).SetNoDataValue(0.0)
        outputs[colour] = (tmp, ds)
    cells = dict.fromkeys(CLASSES, 0)

    started = time.monotonic()
    for n, ((ty, tx), members) in enumerate(sorted(blocks.items()), 1):
        r0, c0 = ty * size, tx * size
        window = overlap.Window(minx + c0 * p, maxy - r0 * p,
                                min(size, width - c0), min(size, height - r0), p)
        stack = {}
        for r in members:
            array = overlap.read(window, r["tif"])
            stack[r["kast"]] = array if r["kast"] not in stack else np.maximum(stack[r["kast"]], array)
        for colour, array in stack.items():
            if (array > 0.0).any():
                outputs[colour][1].GetRasterBand(1).WriteArray(array, c0, r0)
                cells[colour] += int((array > 0.0).sum())
        if n % 50 == 0 or n == len(blocks):
            print(f"  {n}/{len(blocks)} blocks  ({time.monotonic() - started:.0f} s)", flush=True)

    for colour in CLASSES:
        tmp, ds = outputs.pop(colour)
        final = QC_RASTERS / f"corridors_{colour}.tif"
        if cells[colour]:
            ds.GetRasterBand(1).FlushCache()
            ds.BuildOverviews("AVERAGE", overlap.OVERVIEWS)
        ds = None
        for old in (final, final.with_name(final.name + ".ovr"), final.with_name(final.name + ".aux.xml")):
            old.unlink(missing_ok=True)
        if cells[colour]:
            tmp.replace(final)
            print(f"  {colour:<6} {cells[colour]:>10d} cells -> {final.name}")
        else:
            tmp.unlink()
    # A class this app does not have (purple) must not be stacked in.
    (QC_RASTERS / f"corridors_{overlap.PENDING}.tif").unlink(missing_ok=True)


def tiles(rows: list[dict[str, Any]]) -> None:
    """The class rasters, then the tiles from them, easiest class on top."""
    class_rasters(rows)
    TILES.mkdir(parents=True, exist_ok=True)
    corridor_tiles.build(QC_RASTERS, TILES, render._style, order=TILE_ORDER)


def write_backend(rows: list[dict[str, Any]], made: str) -> None:
    """What the API checks against: each corridor's class, and the regions in map order."""
    regions = list(dict.fromkeys(c["region"] for c in rows))
    BACKEND_FILE.write_text(json.dumps(
        {"made": made, "regions": regions, "classes": {str(c["id"]): c["kast"] for c in rows}},
        separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")


def build(out_dir: Path) -> None:
    rows, sources = corridors()
    styles = {k: render._style(k) for k in CLASSES}

    target = out_dir / "corridors"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)

    index, outlines = [], []
    started = time.monotonic()
    for done, c in enumerate(rows, 1):
        b = _png(c["tif"], target / f"{c['id']:04d}.png", styles[c["kast"]])
        index.append({"id": c["id"], "region": c["region"], "kast": c["kast"],
                      "bbox": [round(b[k], 6) for k in ("west", "south", "east", "north")]})
        shape = _outline(c["tif"])
        if shape is not None:
            outlines.append({"type": "Feature", "properties": {"id": c["id"]}, "geometry": shape})
        if done % 200 == 0:
            print(f"  {done}/{len(rows)}  ({time.monotonic() - started:.0f} s)")

    made = time.strftime("%Y-%m-%dT%H:%M:%S")
    (target / "index.json").write_text(json.dumps(
        {"made": made, "sources": sources, "corridors": index},
        separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    (target / "outlines.json").write_text(json.dumps(
        {"type": "FeatureCollection", "features": outlines}, separators=(",", ":")), encoding="utf-8")
    write_backend(rows, made)
    write_regions(target)

    counts = {k: sum(c["kast"] == k for c in rows) for k in CLASSES}
    size = sum(p.stat().st_size for p in target.iterdir())
    print(f"{len(index)} corridors {counts}, {size / 1e6:.1f} MB -> {target}")
    print(f"outlines.json {(target / 'outlines.json').stat().st_size / 1e6:.1f} MB, "
          f"sources {sources}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m qc_app.prepare", description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--backend-only", action="store_true", help="only backend/corridors.json")
    parser.add_argument("--tiles-only", action="store_true", help="only the class rasters and tiles")
    parser.add_argument("--no-tiles", action="store_true", help="everything but the class rasters and tiles")
    parser.add_argument("--regions-only", action="store_true", help="only corridors/regions.json")
    args = parser.parse_args(argv)
    if args.backend_only:
        write_backend(corridors()[0], time.strftime("%Y-%m-%dT%H:%M:%S"))
        return 0
    if args.regions_only:
        write_regions(args.out / "corridors")
        return 0
    if not args.tiles_only:
        build(args.out)
    if not args.no_tiles:
        tiles(corridors()[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

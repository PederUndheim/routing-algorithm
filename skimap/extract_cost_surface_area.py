"""Appendix figure: an area's cost surface build, every layer in one folder.

Cuts out an area and writes everything a "how the cost surface is built"
figure needs, all on the same 10 m cells, into data/appendix_cost_surface/<name>/:

    <name>/
      source/      the national inputs as delivered - DEM, PRA, runout,
                   windshelter, forest, GPS tracks (rasters, values and
                   dtypes unchanged) and roads, tractor trails, water
                   (vectors, clipped to the area)
      derived/     the national layers the build reads that are computed
                   from those: slope, pra_runout and the 0/1 masks
      cost_parts/  cost_surface.surface.DEBUG_LAYERS for the area - each
                   function's output, in build order, ending in the surface -
                   plus the barriers (05a-) and reductions (07a-) one by one
      area.gpkg    the extent as a polygon
      config_used.json   every cost parameter the cost_parts were built with
      README.md    what each file is, its units and its value range

The cost parts are not copied from data/cost_surface/debug: the tiles under
the area are rebuilt with debug on, into a scratch folder that is deleted
afterwards, so data/cost_surface/tiles is never written to. They are built
per whole tile and then cut, exactly as production does it - the track
reduction ranks density within each tile, so building only the window would
give different numbers. The README says whether the rebuilt surface matches
the production tiles cell for cell; if config.py has moved since production
was built, it will not.

Only the files this writes are overwritten, so a QGIS/ArcGIS project kept in
the folder survives a re-run. Close the layers first; Windows locks open files.

Run with the QGIS Python (the package imports osgeo):

    & "C:\\Program Files\\QGIS 4.2.0\\bin\\python-qgis.bat" extract_cost_surface_area.py
    ... extract_cost_surface_area.py --figure-area kattfjordeidet
    ... extract_cost_surface_area.py --area 06_romsdalen --name romsdalen
    ... extract_cost_surface_area.py --bbox 118000 6952000 134000 6968000 --name isfjorden_head

With no selector it rebuilds every area in FIGURE_AREAS, each into its own
subfolder.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# Same as plot_cost_functions.py: the package sits at HERE/skimap.
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
from osgeo import gdal  # noqa: E402

from skimap import config, paths  # noqa: E402

gdal.UseExceptions()

Extent = tuple[float, float, float, float]   # minx, miny, maxx, maxy

OUT_ROOT = paths.DATA / "appendix_cost_surface"

# The areas the appendix figure is laid out from: name -> (bbox, place).
# Whole tiles, so nothing is cut through a tile's track ranking.
FIGURE_AREAS = {
    # The 04_isfjorden tile and its neighbours west, east and south.
    "isfjorden": ((104495, 6939505, 164495, 6979505), "Isfjorden / Romsdalen, 3 x 2 tiles"),
    # tile_624500_7719500, which Kattfjordeidet sits in the middle of, and all eight around it.
    "kattfjordeidet": ((604495, 7699505, 664495, 7759505), "Kattfjordeidet / Kvaloya, 3 x 3 tiles"),
}

_CREATE = ["TILED=YES", "COMPRESS=DEFLATE", "NUM_THREADS=ALL_CPUS"]

# name -> (what it holds, which build steps read it)
SOURCE_RASTERS = {
    "dem": ("Elevation, m", "derived/slope"),
    "pra": ("Potential release area, release probability in % (1-99); "
            "-128 = no release area, an answer and not a hole",
            "derived/pra_runout"),
    "runout": ("Distance from the nearest release area, m; "
               "10000 = beyond reach, an answer and not a hole",
               "derived/pra_runout"),
    "windshelter": ("Wind shelter index, -; negative on exposed crests, positive in bowls",
                    "02_windshelter_cost, 04b_ridge_cost"),
    "forest": ("Forest, read as forest > 0",
               "derived/tractorroad_trail_forest, 08_track_reduction (ceiling)"),
    "tracks": ("GPS track density, passes per cell", "08_track_reduction"),
}

SOURCE_VECTORS = {
    "roads": "derived/road",
    "tractor_trails": "derived/tractorroad_trail_forest, derived/bridge",
    "water": "derived/ocean, derived/bridge (rivers)",
}

DERIVED = {
    "slope": ("Slope, degrees, from source/dem", "01_slope_cost, 05_barriers, 06_reduction_gate"),
    "pra_runout": ("Avalanche cost, cost units, from source/pra + source/runout "
                   "(data_preprocessing.derived.pra_runout)",
                   "03_pra_runout_cost, 06_reduction_gate"),
    "road": ("0/1 mask, source/roads rasterized", "07_after_reductions"),
    "tractorroad_trail_forest": ("0/1 mask, source/tractor_trails rasterized, inside forest",
                                 "07_after_reductions"),
    "bridge": ("0/1 mask, tractor trails crossing a river", "07_after_reductions"),
    "tractorroad_trail": ("0/1 mask, every tractor road and trail in source/tractor_trails; "
                          "the build reads only the forest part (tractorroad_trail_forest)",
                          "derived/tractorroad_trail_forest, derived/bridge"),
}

# The reductions in the order cost_surface.surface applies them, and the
# split part each gets here. The order matters only for the check against 07.
REDUCTIONS = (
    ("road", "07a_road_reduction"),
    ("tractorroad_trail_forest", "07b_trail_reduction"),
    ("bridge", "07c_bridge_reduction"),
)
STEEP_BARRIER = "05a_steep_slope_barrier"
AFTER_BARRIERS = "05z_after_barriers"
UNROUNDED = "08z_cost_surface_unrounded"

COST_PARTS = {
    "01_slope_cost": "derived/slope through transforms.slope_cost",
    "02_windshelter_cost": "source/windshelter through transforms.windshelter_cost "
                           "(holes filled at the logistic midpoint)",
    "03_pra_runout_cost": "derived/pra_runout as read, already in cost units",
    "04_terrain_weighted_sum": "01-03 weighted by config.WEIGHTS, clipped to MIN_COST..BASE_MAX_COST",
    "04a_steep_edge": "cost added at the edge of steep ground (config.STEEP_EDGE; 0 when off)",
    "04b_ridge_cost": "extra charged where windshelter <= RIDGE_COST threshold",
    "05_barriers": "steep slope barrier (combine.steep_slope_barrier) MAX the masks in config.BARRIERS",
    STEEP_BARRIER: "05_barriers' steep-slope part alone: combine.steep_slope_barrier on "
                   "derived/slope, 0 below its start angle",
    # 05b, 05c ...: one per barrier in config.BARRIERS, added by split_barrier_parts()
    AFTER_BARRIERS: "the whole surface after step 2: max(04 + 04a + 04b, 05), "
                    "what the reductions start from",
    "06_reduction_gate": "0..1, how much of a road/trail/bridge reduction may apply (slope x pra_runout)",
    "07_after_reductions": "cost once roads, forest trails and bridges are MINed in",
    "07a_road_reduction": "cost units derived/road takes off on its own, gated by 06",
    "07b_trail_reduction": "cost units derived/tractorroad_trail_forest takes off on its own, gated by 06",
    "07c_bridge_reduction": "cost units derived/bridge takes off on its own, gated by 06",
    "08_track_reduction": "cost units the GPS tracks took off",
    UNROUNDED: "the whole surface after step 5, before rounding: "
               "clip(max(max(07, 05) - 08, MIN_COST), MIN_COST, MAX_COST); 09 is this rounded",
    "09_cost_surface": "the result, uint16, the numbers the router reads",
}

# Everything in config.py that decides what the cost parts hold.
CONFIG_KEYS = (
    "PIXEL_SIZE", "MIN_COST", "ROAD_TRAIL_COST", "BASE_MAX_COST", "MAX_COST", "BARRIER_COST",
    "BARRIERS", "VECTOR_LAYERS", "PRA_RUNOUT", "SLOPE", "WINDSHELTER", "RIDGE_COST",
    "WEIGHTS", "STEEP_EDGE", "STEEP_SLOPE_BARRIER", "BARRIERS_AFTER_REDUCTIONS",
    "REDUCTION_GATE", "TRACKS", "PROFILE",
)


# --- the area ------------------------------------------------------------


def tile_cells(tile) -> Extent:
    """The cells a tile's cost surface covers: raster.tile_origin, 2000 x 2000.

    Half a pixel off the tile polygon (config.RASTER_ORIGIN), so not
    ridges.tile_extent, which snaps outward and comes out one column wider.
    """
    from skimap.raster import tile_origin

    x0, top = tile_origin(tile)
    return (x0, top - config.TILE_SIZE, x0 + config.TILE_SIZE, top)


def resolve_areas(args) -> list[tuple[str, Extent, str]]:
    """(folder name, extent, place) for each area the command line asks for."""
    from skimap.data_preprocessing.ridges import _snap_bounds, areas
    from skimap.grid import iter_tiles

    def named(name: str) -> str:
        if not args.name:
            raise SystemExit("--tile, --area and --bbox need --name for the folder")
        return args.name

    if args.bbox:
        return [(named("bbox"), _snap_bounds(*args.bbox),
                 "bbox " + " ".join(f"{v:.0f}" for v in args.bbox))]
    if args.tile:
        return [(named("tile"), tile_cells(next(iter_tiles(only=[args.tile]))), args.tile)]
    if args.area:
        known = areas()
        if args.area not in known:
            raise SystemExit(f"No area {args.area!r}. Known: {sorted(known)}")
        spec = known[args.area]
        place = f"{args.area} ({spec.get('place', '')})"
        if "bbox" in spec:
            return [(named("area"), _snap_bounds(*(float(v) for v in spec["bbox"])), place)]
        return [(named("area"), tile_cells(next(iter_tiles(only=[spec["tile"]]))),
                 f"{place}, {spec['tile']}")]
    wanted = args.figure_area or list(FIGURE_AREAS)
    unknown = set(wanted) - set(FIGURE_AREAS)
    if unknown:
        raise SystemExit(f"No figure area {sorted(unknown)}. Known: {sorted(FIGURE_AREAS)}")
    return [(name, _snap_bounds(*FIGURE_AREAS[name][0]), FIGURE_AREAS[name][1])
            for name in wanted]


def tiles_under(extent: Extent) -> list:
    from skimap.grid import iter_tiles

    minx, miny, maxx, maxy = extent
    out = []
    for t in iter_tiles():
        x0, y0, x1, y1 = tile_cells(t)
        if x0 < maxx and x1 > minx and y0 < maxy and y1 > miny:
            out.append(t)
    if not out:
        raise SystemExit(f"No tile of the grid covers {extent}")
    return out


# --- cutting -------------------------------------------------------------


def cut_raster(src: Path, dst: Path, extent: Extent) -> Path:
    """A pixel window out of a layer on the national lattice. No resampling:
    the extent sits on the lattice, so this is a plain crop."""
    minx, miny, maxx, maxy = extent
    dst.parent.mkdir(parents=True, exist_ok=True)
    gdal.Translate(str(dst), str(src), projWin=[minx, maxy, maxx, miny],
                   creationOptions=_CREATE)
    return dst


def cut_vector(src: Path, dst: Path, extent: Extent) -> Path:
    """Clip a vector source to the extent.

    Clipping a polygon along the box edge can leave a GEOMETRYCOLLECTION of
    the polygon and a sliver of boundary line, which ArcGIS will not draw in
    a polygon layer. Those keep only the parts of the layer's own type, as
    one multi geometry, which drops the slivers.
    """
    from osgeo import ogr

    ds = ogr.Open(str(src))
    flat = ogr.GT_Flatten(ds.GetLayer(0).GetGeomType())
    ds = None
    part, multi = {ogr.wkbPolygon: (ogr.wkbPolygon, ogr.wkbMultiPolygon),
                   ogr.wkbMultiPolygon: (ogr.wkbPolygon, ogr.wkbMultiPolygon),
                   ogr.wkbLineString: (ogr.wkbLineString, ogr.wkbMultiLineString),
                   ogr.wkbMultiLineString: (ogr.wkbLineString, ogr.wkbMultiLineString),
                   }.get(flat, (None, None))
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.unlink(missing_ok=True)
    gdal.VectorTranslate(str(dst), str(src), format="GPKG",
                         spatFilter=list(extent), clipSrc=list(extent))
    if part is None:
        return dst

    def keep(geom, into):
        """Every `part` inside geom, however deeply nested, added to `into`.
        ogr.ForceToMulti* will not do it: a mixed collection comes back as is."""
        t = ogr.GT_Flatten(geom.GetGeometryType())
        if t == part:
            into.AddGeometry(geom)
        elif t in (multi, ogr.wkbGeometryCollection):
            for i in range(geom.GetGeometryCount()):
                keep(geom.GetGeometryRef(i), into)

    # The clip runs after any -nlt conversion, so the collections it makes
    # have to be fixed here, once they exist.
    ds = ogr.Open(str(dst), 1)
    lyr = ds.GetLayer(0)
    for feat in lyr:
        geom = feat.GetGeometryRef()
        if geom is not None and ogr.GT_Flatten(geom.GetGeometryType()) == ogr.wkbGeometryCollection:
            fixed = ogr.Geometry(multi)
            keep(geom, fixed)
            feat.SetGeometry(fixed)
            lyr.SetFeature(feat)
    ds = None
    return dst


def build_cost_parts(tiles: list, extent: Extent, out: Path, work: Path) -> dict[str, int]:
    """Rebuild the tiles with debug on into `work`, cut each part to the area.

    Returns, per tile, how many cells of the rebuilt surface differ from the
    production tile (-1 where there is no production tile to compare with).
    """
    from skimap.cost_surface.surface import DEBUG_LAYERS, build_cost_surface
    from skimap.data_preprocessing import tracks as track_scale

    scale = track_scale.load_scale()
    differs: dict[str, int] = {}
    for i, tile in enumerate(tiles, 1):
        print(f"  [{i}/{len(tiles)}] {tile.tile_id}: building with debug", flush=True)
        built = build_cost_surface(tile, scale=scale, debug=True, label=tile.tile_id,
                                   tiles_root=work / "tiles", debug_root=work / "debug")
        prod = paths.cost_surface(tile.tile_id)
        differs[tile.tile_id] = (int((read(built) != read(prod)).sum())
                                 if prod.exists() else -1)

    for name in DEBUG_LAYERS:
        parts = [str(work / "debug" / t.tile_id / f"{name}.tif") for t in tiles]
        vrt = work / f"{name}.vrt"
        gdal.BuildVRT(str(vrt), parts)
        cut_raster(vrt, out / "cost_parts" / f"{name}.tif", extent)
    return differs


def read(path: Path) -> np.ndarray:
    ds = gdal.Open(str(path))
    arr = ds.GetRasterBand(1).ReadAsArray()
    ds = None
    return arr


def split_barrier_parts() -> dict[str, str]:
    """05b, 05c ...: file name -> config.BARRIERS layer, for each enabled barrier."""
    names = [n for n, on in config.BARRIERS.items() if on]
    return {f"05{chr(ord('b') + i)}_{n}_barrier": n for i, n in enumerate(names)}


def add_split_parts(out: Path, *, block_rows: int = 500) -> int:
    """Write the barriers and the reductions one by one, beside the combined
    05 and 07 they are part of.

    The build only ever holds these combined, so they are recomputed here
    with its own functions from the layers already cut. Every one is a
    per-cell operation, so a cut window gives exactly what the tile did.

    A reduction's part is what it would take off alone, from the cost the
    reductions start from - max(04 + 04a + 04b, 05). Where two overlap the
    parts add up to more than 07 took off. Two checks against what the build
    wrote: the reductions applied in its own order have to give 07 back, and
    08z rounded has to give 09 back. Returns the number of cells where either
    fails.
    """
    from skimap.cost_surface import combine

    def src(rel: str) -> gdal.Dataset:
        return gdal.Open(str(out / rel))

    ref = src("cost_parts/09_cost_surface.tif")
    w, h = ref.RasterXSize, ref.RasterYSize
    barriers = split_barrier_parts()
    names = [STEEP_BARRIER, *barriers, AFTER_BARRIERS, *(part for _, part in REDUCTIONS),
             UNROUNDED]
    drv = gdal.GetDriverByName("GTiff")
    dst = {}
    for name in names:
        ds = drv.Create(str(out / "cost_parts" / f"{name}.tif"), w, h, 1, gdal.GDT_Float32,
                        options=[*_CREATE, "PREDICTOR=3"])
        ds.SetGeoTransform(ref.GetGeoTransform())
        ds.SetProjection(ref.GetProjection())
        ds.GetRasterBand(1).SetNoDataValue(config.NODATA)
        dst[name] = ds

    inputs = {
        "valid": "cost_parts/09_cost_surface.tif",
        "slope": "derived/slope.tif",
        "terrain": "cost_parts/04_terrain_weighted_sum.tif",
        "edge": "cost_parts/04a_steep_edge.tif",
        "ridge": "cost_parts/04b_ridge_cost.tif",
        "barriers": "cost_parts/05_barriers.tif",
        "gate": "cost_parts/06_reduction_gate.tif",
        "after": "cost_parts/07_after_reductions.tif",
        "tracks": "cost_parts/08_track_reduction.tif",
        **{n: f"derived/{n}.tif" for n in barriers.values()},
        **{n: f"derived/{n}.tif" for n, _ in REDUCTIONS},
    }
    opened = {k: src(v) for k, v in inputs.items()}
    nodata_slope = opened["slope"].GetRasterBand(1).GetNoDataValue()
    mismatches = 0

    for y in range(0, h, block_rows):
        rows = min(block_rows, h - y)
        a = {k: ds.GetRasterBand(1).ReadAsArray(0, y, w, rows) for k, ds in opened.items()}
        valid = a["valid"] != config.COST_NODATA
        slope = np.where(a["slope"] == nodata_slope, 0.0, a["slope"]).astype(np.float32)

        parts = {STEEP_BARRIER: combine.steep_slope_barrier(slope, **config.STEEP_SLOPE_BARRIER)}
        for part, layer in barriers.items():
            parts[part] = combine.barrier_from_mask(a[layer] > 0, barrier_value=config.BARRIER_COST,
                                                    min_cost=config.MIN_COST)

        start = combine.max_combine(a["terrain"] + a["edge"] + a["ridge"], a["barriers"])
        parts[AFTER_BARRIERS] = start
        cost = start
        for layer, part in REDUCTIONS:
            mask = a[layer] > 0
            alone = combine.min_combine(start, combine.reduction_from_mask(
                mask, a["gate"], low_value=config.ROAD_TRAIL_COST, elsewhere=start))
            parts[part] = start - alone
            cost = combine.min_combine(cost, combine.reduction_from_mask(
                mask, a["gate"], low_value=config.ROAD_TRAIL_COST, elsewhere=cost))
        mismatches += int((cost[valid] != a["after"][valid]).sum())

        # Steps 4 and 5 as surface.py runs them, from the 07 it wrote; the
        # rounding is the only thing left between this and 09.
        final = a["after"]
        if config.BARRIERS_AFTER_REDUCTIONS:
            final = combine.max_combine(final, a["barriers"])
        final = np.maximum(final - a["tracks"], config.MIN_COST)
        parts[UNROUNDED] = np.clip(final, config.MIN_COST, config.MAX_COST)
        rounded = combine.clip_round(final, min_cost=config.MIN_COST, max_cost=config.MAX_COST)
        mismatches += int((rounded[valid] != a["valid"][valid]).sum())

        for name, arr in parts.items():
            dst[name].GetRasterBand(1).WriteArray(
                np.where(valid, arr, config.NODATA).astype(np.float32), 0, y)

    for ds in dst.values():
        ds.FlushCache()
    dst = opened = ref = None
    return mismatches


# --- describing ----------------------------------------------------------


def value_range(path: Path) -> str:
    ds = gdal.Open(str(path))
    band = ds.GetRasterBand(1)
    arr = band.ReadAsArray().astype(np.float64)
    nodata = band.GetNoDataValue()
    dtype = gdal.GetDataTypeName(band.DataType)
    size = f"{ds.RasterXSize} x {ds.RasterYSize}"
    ds = None
    valid = np.isfinite(arr) if nodata is None else (np.isfinite(arr) & (arr != nodata))
    nd = "none" if nodata is None else f"{nodata:g}"
    if not valid.any():
        return f"{dtype} | {size} | {nd} | all nodata"
    v = arr[valid]
    if v.min() == v.max():
        # A 0/1 mask stored with nodata 0: its range says nothing, its extent does.
        return (f"{dtype} | {size} | {nd} | {v.min():g} in {v.size} cells "
                f"({100 * v.size / arr.size:.2f} %)")
    return f"{dtype} | {size} | {nd} | {v.min():g} .. {v.max():g} (mean {v.mean():.3g})"


def write_readme(out: Path, *, place: str, extent: Extent, tiles: list,
                 differs: dict[str, int], skipped: list[str], split_mismatches: int) -> None:
    minx, miny, maxx, maxy = extent
    px = config.PIXEL_SIZE
    lines = [
        f"# Cost surface build: {place}",
        "",
        "Written by `skimap/extract_cost_surface_area.py` - re-run it rather than "
        "editing these files.",
        "",
        f"- Extent (EPSG:{config.CRS_EPSG}): {minx:.0f} {miny:.0f} {maxx:.0f} {maxy:.0f} - "
        f"{(maxx - minx) / 1000:g} x {(maxy - miny) / 1000:g} km, "
        f"{math.ceil((maxx - minx) / px)} x {math.ceil((maxy - miny) / px)} cells of {px:g} m",
        "- Every raster here is on the same cells, so they overlay exactly.",
        f"- Built from tiles: {', '.join(t.tile_id for t in tiles)}",
        "- Parameters: `config_used.json`"
        + (f" (profile {config.PROFILE})" if config.PROFILE else ""),
    ]
    for tile_id, n in differs.items():
        if n == 0:
            lines.append(f"- `cost_parts/09_cost_surface` matches the production tile "
                         f"{tile_id} cell for cell.")
        elif n > 0:
            lines.append(f"- **`cost_parts/09_cost_surface` differs from the production tile "
                         f"{tile_id} in {n} cells**: config.py has changed since production "
                         f"was built. The parts are the current config's.")
        else:
            lines.append(f"- No production tile {tile_id} to compare with.")
    if skipped:
        lines.append(f"- Not written, the layer does not reach this area: {', '.join(skipped)}")

    def table(title: str, rows: list[tuple[str, str, str]]) -> None:
        feeds_col = any(feeds for _, _, feeds in rows)
        head = ["File", "Holds", *(["Feeds"] if feeds_col else []),
                "Type", "Size", "Nodata", "Range"]
        lines.extend(["", f"## {title}", "",
                      "| " + " | ".join(head) + " |", "|" + "---|" * len(head)])
        for path, holds, feeds in rows:
            f = out / path
            if f.exists():
                cells = [f"`{path}`", holds, *([feeds] if feeds_col else []), value_range(f)]
                lines.append("| " + " | ".join(cells) + " |")

    table("source/ - the inputs as delivered", [
        (f"source/{n}.tif", holds, feeds) for n, (holds, feeds) in SOURCE_RASTERS.items()])
    lines.extend(["", "Vectors, clipped to the extent, every feature and attribute kept. "
                  "The filter each derived mask was rasterized with is "
                  "`VECTOR_LAYERS` in `config_used.json`.", ""])
    for name, feeds in SOURCE_VECTORS.items():
        if (out / "source" / f"{name}.gpkg").exists():
            lines.append(f"- `source/{name}.gpkg` - feeds {feeds}")

    derived_rows = [(f"derived/{n}.tif", holds, feeds) for n, (holds, feeds) in DERIVED.items()]
    derived_rows += [(f"derived/{n}.tif", "0/1 mask, source/water rasterized", "05_barriers")
                     for n in barrier_layers()]
    table("derived/ - computed from the sources, read by the build", derived_rows)

    parts = dict(COST_PARTS)
    for part, layer in split_barrier_parts().items():
        parts[part] = (f"05_barriers' {layer} part alone: derived/{layer} at BARRIER_COST, "
                       f"MIN_COST elsewhere")
    table("cost_parts/ - cost_surface.surface, step by step", [
        (f"cost_parts/{n}.tif", holds, "") for n, holds in sorted(parts.items())])
    lines.extend([
        "",
        "01-08 are Float32 in cost units, masked to the ground the surface covers; "
        "09 is the uint16 surface. The identity is "
        "`09 = round(clip(max(07, 05) - 08, MIN_COST, MAX_COST))`.",
        "",
        "05a-05c, 05z, 07a-07c and 08z are not written by the build, which only ever holds "
        "them combined or in memory; they are recomputed here from the layers in this "
        "folder with its own functions. `05_barriers` is the MAX of 05a-05c. Each of "
        "07a-07c is what that reduction takes off on its own, from `05z_after_barriers`; "
        "where two overlap they add up to more than "
        "was taken off in total. Applied in the build's order (road, trail, bridge) "
        "they have to give `07_after_reductions` back, and 08z rounded has to give "
        "`09_cost_surface` back: "
        + ("both do, in every cell."
           if split_mismatches == 0 else
           f"**{split_mismatches} cells do not.**"),
        "",
    ])
    (out / "README.md").write_text("\n".join(lines), encoding="utf-8")


def barrier_layers() -> list[str]:
    return [name for name, on in config.BARRIERS.items() if on]


# --- main ----------------------------------------------------------------


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    where = ap.add_mutually_exclusive_group()
    where.add_argument("--figure-area", nargs="+", choices=sorted(FIGURE_AREAS),
                       help="only these of FIGURE_AREAS (default: all of them)")
    where.add_argument("--area", help="a named study area, see data_preprocessing.ridges.AREAS")
    where.add_argument("--tile", help="a tile id, e.g. tile_124500_6959500")
    where.add_argument("--bbox", nargs=4, type=float, metavar=("MINX", "MINY", "MAXX", "MAXY"),
                       help=f"EPSG:{config.CRS_EPSG} metres, snapped outward to the 10 m cells")
    ap.add_argument("--name", help="subfolder for --area/--tile/--bbox")
    ap.add_argument("--out", type=Path, default=OUT_ROOT,
                    help=f"parent folder (default {OUT_ROOT})")
    args = ap.parse_args(argv)

    if config.PROFILE:
        print(f"using profile {config.PROFILE}")
    for name, extent, place in resolve_areas(args):
        extract(args.out / name, name=name, extent=extent, place=place)


def extract(out: Path, *, name: str, extent: Extent, place: str) -> None:
    tiles = tiles_under(extent)
    print(f"{place}\n  extent {extent}\n  tiles {[t.tile_id for t in tiles]}\n  -> {out}")

    skipped: list[str] = []
    print("source/")
    for name in SOURCE_RASTERS:
        try:
            cut_raster(paths.source(name), out / "source" / f"{name}.tif", extent)
        except RuntimeError as exc:   # GDAL: the window is wholly outside the layer
            skipped.append(f"source/{name}")
            print(f"  {name}: skipped ({exc})")
    for name in SOURCE_VECTORS:
        print(f"  {name}.gpkg", flush=True)
        cut_vector(paths.source(name), out / "source" / f"{name}.gpkg", extent)

    print("derived/")
    for name in [*DERIVED, *barrier_layers()]:
        cut_raster(paths.layer(name), out / "derived" / f"{name}.tif", extent)

    print("cost_parts/")
    work = out / "_work"
    shutil.rmtree(work, ignore_errors=True)
    try:
        differs = build_cost_parts(tiles, extent, out, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print("  barriers and reductions split", flush=True)
    split_mismatches = add_split_parts(out)
    if split_mismatches:
        print(f"WARNING: the recomputed parts disagree with 07/09 in {split_mismatches} cells")

    import geopandas as gpd
    from shapely.geometry import box

    area_file = out / "area.gpkg"
    area_file.unlink(missing_ok=True)
    gpd.GeoDataFrame({"name": [name], "place": [place]}, geometry=[box(*extent)],
                     crs=config.CRS_EPSG).to_file(area_file, layer="area", driver="GPKG")

    used = {k: getattr(config, k) for k in CONFIG_KEYS}
    used["track_scale"] = (json.loads(paths.TRACK_SCALE.read_text(encoding="utf-8-sig"))
                           if paths.TRACK_SCALE.exists() else None)
    (out / "config_used.json").write_text(json.dumps(used, indent=2, ensure_ascii=False,
                                                     default=str), encoding="utf-8")

    write_readme(out, place=place, extent=extent, tiles=tiles, differs=differs,
                 skipped=skipped, split_mismatches=split_mismatches)
    for tile_id, n in differs.items():
        if n > 0:
            print(f"NOTE: rebuilt {tile_id} differs from production in {n} cells")
    print(f"done -> {out}")


if __name__ == "__main__":
    main()

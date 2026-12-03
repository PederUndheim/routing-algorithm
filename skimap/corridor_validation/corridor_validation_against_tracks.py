"""How well the corridors match where the validation tours were skied.

Each tour assigned in uphill_working (its legs cut to the tour, unrelated
ones removed) is scored against its primary corridor in two versions, the
ones validation_corridors.py gathers:

    no_tracks  routed with no track reduction, narrow band - the fair test,
               since nothing in it was drawn toward these tracks
    chosen     the final corridor (the final set after Korridorjustering,
               since 2026-12-03) - for comparison only: most chosen models
               make tracked ground cheaper, so they were pulled toward
               these very tracks

The tracks are evidence of good routes, not the answer key: a corridor can
rightly be wider than anyone skied. So the numbers are coverage and use,
then what terrain the two left-out parts are, then whether the corridor's
best part is where people ski.

The corridor is what blue.lyrx draws: values above its first class that is
not fully transparent (0.05). The raster runs out to 0 at the band's edge,
but the outer third or so of it is drawn invisible, and that is not the
corridor anyone looks at. The faint visible edge is tolerance enough, so
there is no GPS buffer.

Tracks are cut into STEP_M pieces, each judged at its midpoint, so a
skin track a hundred people used weighs a hundred times one only a single
person did. Per tour:

A  coverage %         share of track length inside the corridor
B  fill               how much of the corridor the tracks fill, see below
C  terrain            slope class and release area (PRA >= 15) of four
                      sets: tracks outside, tracks inside, corridor
                      untracked, corridor tracked. Outside in gentle ground
                      is a good line the model missed; untracked in steep
                      ground or PRA is width that does harm
D  best part          share of the in-corridor tracks in the corridor's best
                      10/25/50% by area (random = 10/25/50); AUC, the chance
                      a track piece scores higher than a random corridor
                      cell (0.5 = no better than chance); distance from the
                      tracks to the optimal line, median and 90th percentile

More legs fill more of a corridor, so B alone rewards the popular tours.
Every tour has at least FILL_AT legs, so B is also worked out for the same
number of legs on all of them, drawn at random DRAWS times:

    filled %             corridor cells at least one leg crosses, all legs
    untracked %          the rest of the corridor
    filled @40 legs %    the same from 40 legs, the number to compare tours on
    shared %             cells crossed by SHARED_SHARE of the legs or more, at
                         least 2 of them: where people actually go, with the
                         one-off lines and GPS scatter left out
    shared @40 legs %    the same from 40 legs, so 2 of 40
    half of passes in %  smallest share of the corridor holding half of all
                         leg crossings, how concentrated the use is
    tracked band @40 m   filled @40 legs as metres of the mean corridor width,
                         how wide 40 legs spread. Fill falls as a corridor
                         widens, so read fill next to the width or use this

The fill_curves sheet has fill and shared at LEG_STEPS legs for each tour, so
it shows how a corridor fills as tracks are added. The legs_effect sheet checks
the normalising: a number that does not depend on the amount of tracks has a
rank correlation near 0 with legs.

All of that scores the tour's own uphill legs. The track_scopes sheets score
the same corridor against everything recorded around it, cut to the corridor
and AREA_M around it so each group covers the same ground:

    assigned uphill  the tour's own legs, the like-for-like baseline
    all uphill       every uphill leg in the area, assigned to a tour or not
    all tracks       those and the downhill legs. The corridors come from an
                     uphill model and descents follow the fall line, so this
                     one is expected to score lower

Coverage here is of the track distance in the area, so it reads higher than
coverage of the whole tour, where a leg can end far from the corridor.

Summaries take the median over tours, so a tour with 650 legs does not
drown one with 40. From skimap/, after validation_corridors:

    python -m corridor_validation.corridor_validation_against_tracks

Writes data/validation_data/corridor_validation_against_tracks/:

    corridor_validation_against_tracks.xlsx
        compare      key numbers, no_tracks beside chosen
        tours        every number, one row per tour and version
        summary      medians: all, per ATES colour, per region
        terrain      C pooled over all tours, per colour
        fill_curves  B at LEG_STEPS legs, one row per tour, version and step
        fill_by_legs median of those for tours grouped by how many legs they
                     have, each group only up to the legs all of it reaches
        legs_effect  each number against legs and against corridor width
        track_scopes every number per tour, version and group of tracks
        scope_summary  medians of those
    corridor_validation_against_tracks.gpkg
        track_runs          tracks cut where they cross the corridor edge,
                            inside flag
        corridor_untracked  corridor no track touches
    maps/                   one PNG per tour, both versions side by side,
                            worst no_tracks coverage first
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd
import shapely
from osgeo import gdal, ogr, osr

from corridor_validation.make_working_layer import GDB, LAYER
from corridor_validation.up_down_tracks import UP_DOWN, VALIDATION
from corridor_validation.uphill_coverage import STEP_M
from corridor_validation import final_corridors
from corridor_validation.validation_corridors import CHOSEN, NO_TRACKS, NO_TRACKS_OUT, OUT as CORRIDOR_DIR, STYLE
from corridor_validation.validation_stats import write
from skimap import config, lyrx, paths
from skimap.corridors_final.build import footprint

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402

gdal.UseExceptions()
ogr.UseExceptions()

OUT = VALIDATION / "corridor_validation_against_tracks"
VERSIONS = {"no_tracks": NO_TRACKS_OUT, "chosen": CHOSEN}     # name -> folder in CORRIDOR_DIR
NO_TRACK_ROUTES = NO_TRACKS.parent / "routes.gpkg"

SLOPE_CLASSES = ((0.0, "<25°"), (25.0, "25-30°"), (30.0, "30-35°"), (35.0, ">=35°"))
STEEP = 30.0
PRA_RELEASE = config.PRA_RUNOUT["release_threshold"]
TOP_AREA = (0.10, 0.25, 0.50)
SETS = ("tracks outside", "tracks inside", "corridor untracked", "corridor tracked")

LEG_STEPS = (1, 2, 5, 10, 20, 40, 80, 160, 320, 640)
FILL_AT = 40             # legs every tour has, the fill all tours are compared at
SHARED_SHARE = 0.05      # of a tour's legs, for a cell to count as shared
DRAWS = 100              # random draws of legs per tour
DRAW_SEED = 20261103
LEG_GROUPS = ((40, 80), (80, 160), (160, 320), (320, np.inf))
AREA_M = 500.0           # around the corridor, for the groups of all tracks
SCOPES = ("assigned uphill", "all uphill", "all tracks")


# --- inputs -----------------------------------------------------------------

def style_classes(path: Path = STYLE) -> tuple[float, np.ndarray, np.ndarray]:
    """(visible floor, class upper bounds, RGBA 0..1 per class) from a
    classify .lyrx. The floor is the lower bound of the first class drawn
    with any opacity at all."""
    colorizer = json.loads(path.read_text(encoding="utf-8-sig"))["layerDefinitions"][0]["colorizer"]
    bounds = np.array([float(b["upperBound"]) for b in colorizer["classBreaks"]])
    rgba = np.array([lyrx.rgba255(b["color"]) for b in colorizer["classBreaks"]]) / 255.0
    drawn = np.flatnonzero(rgba[:, 3] > 0)
    if not drawn.size:
        raise ValueError(f"{path.name} draws nothing")
    floor = bounds[drawn[0] - 1] if drawn[0] else float(colorizer.get("minimumBreak", 0.0))
    return floor, bounds, rgba


class Raster:
    """A national raster sampled at points, one window per call."""

    def __init__(self, path: Path, fill: float | None = None):
        self.ds = gdal.Open(str(path))
        self.band = self.ds.GetRasterBand(1)
        self.nodata = self.band.GetNoDataValue()
        self.fill = fill      # what nodata means, when it is an answer and not a hole
        self.x0, self.dx, _, self.y0, _, self.dy = self.ds.GetGeoTransform()

    def sample(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        out = np.full(len(x), np.nan)
        if not len(x):
            return out
        px = np.floor((x - self.x0) / self.dx).astype(np.int64)
        py = np.floor((y - self.y0) / self.dy).astype(np.int64)
        on = (px >= 0) & (py >= 0) & (px < self.ds.RasterXSize) & (py < self.ds.RasterYSize)
        if not on.any():
            return out
        c0, r0 = px[on].min(), py[on].min()
        window = self.band.ReadAsArray(int(c0), int(r0), int(px[on].max() - c0 + 1),
                                       int(py[on].max() - r0 + 1)).astype(np.float64)
        values = window[py[on] - r0, px[on] - c0]
        if self.nodata is not None:
            values[values == self.nodata] = np.nan if self.fill is None else self.fill
        out[on] = values
        return out


class Corridor:
    """One corridor tif: values, which cells are drawn, and lookups."""

    def __init__(self, path: Path, floor: float):
        ds = gdal.Open(str(path))
        band = ds.GetRasterBand(1)
        values = band.ReadAsArray().astype(np.float64)
        nodata = band.GetNoDataValue()
        valid = np.isfinite(values) & ((values != nodata) if nodata is not None else True)
        self.values = np.where(valid, values, np.nan)
        self.visible = valid & (values > floor)
        self.transform, self.projection = ds.GetGeoTransform(), ds.GetProjection()
        self.x0, self.dx, _, self.y0, _, self.dy = self.transform
        self.shape = values.shape
        self.cell_m2 = abs(self.dx * self.dy)

    def pixels(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        col = np.floor((x - self.x0) / self.dx).astype(np.int64)
        row = np.floor((y - self.y0) / self.dy).astype(np.int64)
        on = (col >= 0) & (row >= 0) & (col < self.shape[1]) & (row < self.shape[0])
        return row, col, on

    def at(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(drawn?, corridor value) at each point; outside the tif is not drawn."""
        row, col, on = self.pixels(x, y)
        inside = np.zeros(len(x), dtype=bool)
        value = np.full(len(x), np.nan)
        inside[on] = self.visible[row[on], col[on]]
        value[on] = self.values[row[on], col[on]]
        return inside, value

    def cell_centres(self, mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        row, col = np.nonzero(mask)
        return self.x0 + (col + 0.5) * self.dx, self.y0 + (row + 0.5) * self.dy

    def leg_cells(self, geoms: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Which drawn cells each leg crosses: (cell, leg), one pair per leg
        and cell. A cell is its position in this grid, flattened."""
        grid = gdal.GetDriverByName("MEM").Create("", self.shape[1], self.shape[0], 1, gdal.GDT_Byte)
        grid.SetGeoTransform(self.transform)
        grid.SetProjection(self.projection)
        band = grid.GetRasterBand(1)
        srs = osr.SpatialReference(wkt=self.projection)
        cells, owners = [], []
        for leg, wkb in enumerate(shapely.to_wkb(geoms)):
            vector = gdal.GetDriverByName("MEM").Create("", 0, 0, 0, gdal.GDT_Unknown)
            layer = vector.CreateLayer("leg", srs=srs, geom_type=ogr.wkbMultiLineString)
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetGeometry(ogr.CreateGeometryFromWkb(wkb))
            layer.CreateFeature(feature)
            band.Fill(0)
            gdal.RasterizeLayer(grid, [1], layer, burn_values=[1])
            hit = np.flatnonzero((band.ReadAsArray() > 0) & self.visible)
            cells.append(hit)
            owners.append(np.full(len(hit), leg, dtype=np.int64))
        return np.concatenate(cells), np.concatenate(owners)


def segments(geoms: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Every line cut into pieces of at most STEP_M: start, end, and which
    line (position in `geoms`) each came from, in travel order."""
    # Through the parts, not the lines: a MultiLineString's parts share one
    # index, and a piece from one part's end to the next one's start would
    # bridge the gap between them.
    parts, line = shapely.get_parts(shapely.segmentize(geoms, STEP_M), return_index=True)
    xy, part = shapely.get_coordinates(parts, return_index=True)
    same = part[1:] == part[:-1]
    return xy[:-1][same], xy[1:][same], line[part[:-1][same]]


def weighted_quantile(values: np.ndarray, weights: np.ndarray, q: float) -> float:
    keep = np.isfinite(values) & (weights > 0)
    if not keep.any():
        return np.nan
    order = np.argsort(values[keep])
    v, w = values[keep][order], weights[keep][order]
    cum = np.cumsum(w) - 0.5 * w
    return float(np.interp(q * w.sum(), cum, v))


def shared_needs(legs: np.ndarray) -> np.ndarray:
    """How many of `legs` legs have to cross a cell for it to count as shared."""
    return np.maximum(2, np.ceil(SHARED_SHARE * legs)).astype(int)


def fill_curve(cell: np.ndarray, leg: np.ndarray, n_legs: int, n_cells: int,
               rng: np.random.Generator) -> pd.DataFrame:
    """Corridor filled and shared at LEG_STEPS legs, half of them and all of
    them, averaged over DRAWS random draws. Shared starts at FILL_AT legs:
    with fewer, 2 legs is far more than SHARED_SHARE of them."""
    steps = np.array(sorted({s for s in LEG_STEPS if s <= n_legs} | {max(n_legs // 2, 1), n_legs}))
    used, which = np.unique(cell, return_inverse=True)
    needs = shared_needs(steps)
    filled = np.zeros((DRAWS, len(steps)))
    shared = np.full((DRAWS, len(steps)), np.nan)
    for draw in range(DRAWS):
        rank = rng.permutation(n_legs)[leg]
        first = np.full(len(used), n_legs)
        np.minimum.at(first, which, rank)
        filled[draw] = np.searchsorted(np.sort(first), steps)
        for i in np.flatnonzero(steps >= FILL_AT):
            crossings = np.bincount(which[rank < steps[i]], minlength=len(used))
            shared[draw, i] = (crossings >= needs[i]).sum()
    return pd.DataFrame({"legs drawn": steps, "filled %": filled.mean(axis=0) / n_cells * 100.0,
                         "filled sd": filled.std(axis=0) / n_cells * 100.0,
                         "shared %": shared.mean(axis=0) / n_cells * 100.0})


# --- one tour, one corridor ---------------------------------------------------

def slope_class(slope: np.ndarray) -> np.ndarray:
    """Index into SLOPE_CLASSES, -1 where slope is unknown."""
    lows = np.array([low for low, _ in SLOPE_CLASSES])
    out = np.searchsorted(lows, slope, side="right") - 1
    return np.where(np.isfinite(slope), out, -1)


def terrain(slope: np.ndarray, pra: np.ndarray, weight: np.ndarray) -> dict:
    """Raw amounts per slope class and in release area, to pool later."""
    cls = slope_class(slope)
    known = cls >= 0
    out = {"amount": float(weight.sum()), "known": float(weight[known].sum()),
           "pra": float(weight[pra >= PRA_RELEASE].sum())}
    for i, (_, label) in enumerate(SLOPE_CLASSES):
        out[label] = float(weight[cls == i].sum())
    return out


def pct(part: float, whole: float) -> float:
    return part / whole * 100.0 if whole else np.nan


def score(tour: pd.Series, corridor: Corridor, route, legs: np.ndarray, slope: Raster, pra: Raster,
          rng: np.random.Generator) -> tuple[dict, dict, dict, pd.DataFrame]:
    """(numbers, raw terrain per set, pieces for the maps and gpkg, fill curve)."""
    a, b, line = segments(legs)
    mid = (a + b) / 2.0
    length = np.hypot(*(b - a).T)
    inside, value = corridor.at(mid[:, 0], mid[:, 1])

    cell, leg = corridor.leg_cells(legs)
    visible = corridor.visible
    crossings = np.bincount(cell, minlength=visible.size)
    passes = crossings.reshape(visible.shape)
    tracked = visible & (passes > 0)
    untracked = visible & (passes == 0)
    area_m2 = visible.sum() * corridor.cell_m2

    # C: one slope/PRA read per point set
    seg_slope, seg_pra = slope.sample(mid[:, 0], mid[:, 1]), pra.sample(mid[:, 0], mid[:, 1])
    raw = {
        "tracks outside": terrain(seg_slope[~inside], seg_pra[~inside], length[~inside] / 1000.0),
        "tracks inside": terrain(seg_slope[inside], seg_pra[inside], length[inside] / 1000.0),
    }
    for name, mask in (("corridor untracked", untracked), ("corridor tracked", tracked)):
        x, y = corridor.cell_centres(mask)
        raw[name] = terrain(slope.sample(x, y), pra.sample(x, y), np.full(len(x), corridor.cell_m2 / 1e6))

    # D: the corridor's best part against the tracks in it
    cells = np.sort(corridor.values[visible])
    in_value, in_length = value[inside], length[inside]
    lo = np.searchsorted(cells, in_value, side="left")
    hi = np.searchsorted(cells, in_value, side="right")
    auc = float(np.average((lo + 0.5 * (hi - lo)) / len(cells), weights=in_length)) if in_length.sum() else np.nan
    distance = shapely.distance(shapely.points(mid), route) if route is not None else np.full(len(mid), np.nan)

    # B: all legs, then the same number of legs on every tour
    curve = fill_curve(cell, leg, len(legs), int(visible.sum()), rng)
    at = curve.set_index("legs drawn")
    half_way = max(len(legs) // 2, 1)
    busiest = np.sort(crossings[crossings > 0])[::-1]
    half_cells = np.searchsorted(np.cumsum(busiest), busiest.sum() / 2.0) + 1

    total_km = length.sum() / 1000.0
    numbers = {
        "legs": len(legs),
        "track km": total_km,
        "corridor km2": area_m2 / 1e6,
        "mean width m": area_m2 / route.length if route is not None else np.nan,
        "coverage %": pct(length[inside].sum(), length.sum()),
        "filled %": pct(tracked.sum(), visible.sum()),
        "untracked %": pct(untracked.sum(), visible.sum()),
        f"filled @{FILL_AT} legs %": at["filled %"].get(FILL_AT, np.nan),
        f"filled @{FILL_AT} legs sd": at["filled sd"].get(FILL_AT, np.nan),
        f"tracked band @{FILL_AT} m": at["filled %"].get(FILL_AT, np.nan) / 100.0 * area_m2 / route.length
        if route is not None else np.nan,
        "shared %": pct((crossings >= shared_needs(np.array([len(legs)]))[0]).sum(), visible.sum()),
        f"shared @{FILL_AT} legs %": at["shared %"].get(FILL_AT, np.nan),
        "half of passes in %": pct(half_cells, visible.sum()) if len(busiest) else np.nan,
        "filled gain last doubling": at["filled %"][len(legs)] - at["filled %"][half_way],
    }
    for name in SETS:
        r = raw[name]
        numbers[f"{name}: steep {STEEP:.0f}°+ %"] = pct(sum(r[l] for low, l in SLOPE_CLASSES if low >= STEEP), r["known"])
        numbers[f"{name}: PRA %"] = pct(r["pra"], r["amount"])
    for share in TOP_AREA:
        cut = np.quantile(cells, 1.0 - share) if len(cells) else np.nan
        numbers[f"tracks in best {share:.0%} %"] = pct(in_length[in_value >= cut].sum(), in_length.sum())
    numbers["AUC"] = auc
    numbers["to line median m"] = weighted_quantile(distance, length, 0.5)
    numbers["to line p90 m"] = weighted_quantile(distance, length, 0.9)

    pieces = {"a": a, "b": b, "line": line, "inside": inside, "value": value, "length": length,
              "slope": seg_slope, "pra": seg_pra, "untracked": untracked}
    return numbers, raw, pieces, curve


def corridor_area(corridor: Corridor):
    """The corridor and AREA_M around it, as one polygon."""
    masked = np.where(corridor.visible, 1.0, config.NODATA).astype(np.float32)
    shape = shapely.from_wkb(bytes(footprint(masked, corridor.transform, corridor.projection).ExportToWkb()))
    return shapely.buffer(shapely.simplify(shape, abs(corridor.dx)), AREA_M)


def cut_to(geoms: np.ndarray, area) -> np.ndarray:
    """The lines inside `area`, one per input that has any left. A cut can
    also leave a stray point where a line only touches the edge."""
    parts, line = shapely.get_parts(shapely.intersection(geoms, area), return_index=True)
    keep = (shapely.get_type_id(parts) == shapely.GeometryType.LINESTRING) & (shapely.length(parts) > 0)
    if not keep.any():
        return np.array([], dtype=object)
    return shapely.multilinestrings(parts[keep], indices=np.unique(line[keep], return_inverse=True)[1])


def scope_summary(scopes: pd.DataFrame) -> pd.DataFrame:
    metrics = [c for c in scopes.columns if c.endswith("%") or c in ("legs", "track km", "AUC", "to line median m",
                                                                     "to line p90 m", f"tracked band @{FILL_AT} m")]
    scoped = scopes.assign(scope=pd.Categorical(scopes.scope, SCOPES))
    return scoped.groupby(["version", "scope"], observed=True)[metrics].median()


def runs(tour_id: int, version: str, p: dict) -> gpd.GeoDataFrame:
    """Consecutive pieces of one leg on the same side of the corridor edge,
    joined back into lines."""
    a, b, inside = p["a"], p["b"], p["inside"]
    n = len(a)
    if not n:
        return gpd.GeoDataFrame()
    joined = np.r_[False, (p["line"][1:] == p["line"][:-1]) & (inside[1:] == inside[:-1])
                   & np.all(a[1:] == b[:-1], axis=1)]
    run = np.cumsum(~joined) - 1
    ends = np.r_[np.flatnonzero(~joined[1:]), n - 1]
    coords = np.concatenate([a, b[ends]])
    key = np.concatenate([np.arange(n) * 2, ends * 2 + 1])
    owner = np.concatenate([run, run[ends]])
    order = np.argsort(key, kind="stable")
    geoms = shapely.linestrings(coords[order], indices=owner[order])

    weight = p["length"]
    count = np.bincount(run, weights=weight)
    steep = np.bincount(run, weights=weight * (p["slope"] >= STEEP))
    release = np.bincount(run, weights=weight * (p["pra"] >= PRA_RELEASE))
    known_value = np.isfinite(p["value"])
    value = np.bincount(run, weights=np.where(known_value, p["value"], 0) * weight)
    value_w = np.bincount(run, weights=weight * known_value)
    with np.errstate(invalid="ignore", divide="ignore"):
        return gpd.GeoDataFrame({
            "TOUR_ID": tour_id, "version": version, "inside": inside[ends].astype(int),
            "length_m": count, "steep_pct": steep / count * 100.0, "pra_pct": release / count * 100.0,
            "corridor_value": np.where(value_w > 0, value / value_w, np.nan),
        }, geometry=geoms)


# --- maps -------------------------------------------------------------------

def draw(ax, corridor: Corridor, route, p: dict, bounds: np.ndarray, rgba: np.ndarray,
         slope: Raster, extent: tuple, title: str) -> None:
    x0, x1, y0, y1 = extent
    nx, ny = int((x1 - x0) / 10), int((y1 - y0) / 10)
    gx, gy = np.meshgrid(x0 + (np.arange(nx) + 0.5) * 10, y1 - (np.arange(ny) + 0.5) * 10)
    s = slope.sample(gx.ravel(), gy.ravel()).reshape(ny, nx)
    shade = np.where(s >= 35, 0.55, np.where(s >= 30, 0.75, 0.95))
    ax.imshow(np.where(np.isfinite(s), shade, 1.0), cmap="gray", vmin=0, vmax=1, extent=extent)

    cls = np.clip(np.searchsorted(bounds, corridor.values, side="left"), 0, len(bounds) - 1)
    image = np.where(np.isfinite(corridor.values)[..., None], rgba[cls], 0.0)
    cx0, cy1 = corridor.x0, corridor.y0
    ax.imshow(image, extent=(cx0, cx0 + corridor.shape[1] * corridor.dx,
                             cy1 + corridor.shape[0] * corridor.dy, cy1), interpolation="nearest")

    for flag, colour, width in ((True, "#1b1b1b", 0.35), (False, "#e8401c", 0.5)):
        keep = p["inside"] == flag
        segs = np.stack([p["a"][keep], p["b"][keep]], axis=1)
        ax.add_collection(LineCollection(segs, colors=colour, linewidths=width, alpha=0.5))
    if route is not None:
        for part in shapely.get_parts(route):
            xy = shapely.get_coordinates(part)
            ax.plot(xy[:, 0], xy[:, 1], color="#ffd400", lw=2.2)
            ax.plot(xy[:, 0], xy[:, 1], color="#5a4a00", lw=0.6)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, fontsize=9, loc="left")


def map_tour(path: Path, tour: pd.Series, panels: list[tuple[str, Corridor, object, dict, dict]],
             bounds, rgba, slope: Raster) -> None:
    xs, ys = [], []
    for _, corridor, _, p, _ in panels:
        x, y = corridor.cell_centres(corridor.visible)
        xs += [x.min(), x.max(), p["a"][:, 0].min(), p["a"][:, 0].max()]
        ys += [y.min(), y.max(), p["a"][:, 1].min(), p["a"][:, 1].max()]
    pad = 0.05 * max(max(xs) - min(xs), max(ys) - min(ys))
    extent = (min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad)

    fig, axes = plt.subplots(1, len(panels), figsize=(6.2 * len(panels), 6.6))
    for ax, (version, corridor, route, p, n) in zip(np.atleast_1d(axes), panels):
        draw(ax, corridor, route, p, bounds, rgba, slope, extent,
             f"{version}\ncoverage {n['coverage %']:.0f}%   filled {n['filled %']:.0f}%, "
             f"{n[f'filled @{FILL_AT} legs %']:.0f}% at {FILL_AT} legs\n"
             f"AUC {n['AUC']:.2f}   best 25%: {n['tracks in best 25% %']:.0f}%   "
             f"line p50/p90 {n['to line median m']:.0f}/{n['to line p90 m']:.0f} m")
    fig.suptitle(f"TOUR_ID {tour.name}  {tour['TOUR_NAME']}  -  corridor {tour['corridor_id']} "
                 f"({tour['colour']}, {tour['region']})", fontsize=11, x=0.01, ha="left")
    fig.text(0.01, 0.01, "tracks: black inside, red outside   yellow: optimal line   "
             "grey: slope 30-35° / 35°+   blue: corridor as blue.lyrx draws it", fontsize=7)
    fig.tight_layout(rect=(0, 0.02, 1, 0.96))
    fig.savefig(path, dpi=130)
    plt.close(fig)


# --- the run ------------------------------------------------------------------

def routes() -> dict[str, dict]:
    no_tracks = gpd.read_file(NO_TRACK_ROUTES, columns=["tour_fid"])
    chosen = final_corridors.load("routes", columns=["corridor_id"])
    return {"no_tracks": dict(zip(no_tracks.tour_fid.astype(int), no_tracks.geometry)),
            "chosen": dict(zip(chosen.corridor_id.astype(int), chosen.geometry))}


def route_for(version: str, tour: pd.Series, lines: dict[str, dict]):
    if version == "chosen":
        joined = str(tour.joined_corridors) if pd.notna(tour.joined_corridors) else ""
        found = [lines["chosen"].get(int(float(c))) for c in [tour.corridor_id, *joined.split(",")] if str(c).strip()]
    else:
        found = [lines["no_tracks"].get(int(f)) for f in str(tour.tour_fids).split(",")]
    found = [g for g in found if g is not None]
    return shapely.union_all(found) if found else None


def summarise(tours: pd.DataFrame) -> pd.DataFrame:
    metrics = [c for c in tours.columns if c.endswith("%") or c in ("AUC", "to line median m", "to line p90 m",
                                                                   "legs", "track km", "corridor km2",
                                                                   "mean width m", f"tracked band @{FILL_AT} m",
                                                                   "filled gain last doubling")]
    regions = list(dict.fromkeys(tours.sort_values("corridor_id").region))     # north to south
    groups = [("all", "all", tours)]
    groups += [("colour", c, tours[tours.colour == c]) for c in ("green", "blue", "red", "black")]
    groups += [("region", r, tours[tours.region == r]) for r in regions]
    rows = []
    for kind, group, frame in groups:
        for version in VERSIONS:
            part = frame[frame.version == version]
            if len(part):
                rows.append({"by": kind, "group": group, "version": version, "tours": len(part),
                             **part[metrics].median()})
    return pd.DataFrame(rows).set_index("by")


def pool_terrain(raw_rows: list[dict]) -> pd.DataFrame:
    frame = pd.DataFrame(raw_rows)
    labels = [l for _, l in SLOPE_CLASSES]
    out = []
    for group, part in [("all", frame)] + list(frame.groupby("colour")):
        summed = part.groupby(["version", "set"])[["amount", "known", "pra"] + labels].sum()
        table = pd.DataFrame({"colour": group, "amount": summed.amount})
        for l in labels:
            table[f"{l} %"] = summed[l] / summed.known * 100.0
        table[f"PRA >= {PRA_RELEASE:.0f} %"] = summed.pra / summed.amount * 100.0
        out.append(table.reset_index())
    table = pd.concat(out)
    table["unit"] = np.where(table.set.str.startswith("tracks"), "km", "km2")
    table["set"] = pd.Categorical(table.set, SETS)
    table["colour"] = pd.Categorical(table.colour, ["all", "green", "blue", "red", "black"])
    return table.sort_values(["colour", "version", "set"]).set_index("colour")


def fill_by_legs(tours: pd.DataFrame, curves: pd.DataFrame) -> pd.DataFrame:
    """Median fill per step, tours grouped by their legs. A group stops at the
    legs all of it reaches, so a curve never changes which tours it holds."""
    legs = tours.drop_duplicates("TOUR_ID").set_index("TOUR_ID").legs
    rows = []
    for low, high in LEG_GROUPS:
        members = legs.index[(legs >= low) & (legs < high)]
        label = f"{low}+ legs" if np.isinf(high) else f"{low}-{int(high) - 1} legs"
        part = curves[curves.TOUR_ID.isin(members) & curves["legs drawn"].isin(LEG_STEPS)
                      & (curves["legs drawn"] <= low)]
        for (version, step), frame in part.groupby(["version", "legs drawn"]):
            rows.append({"legs of tour": label, "version": version, "tours": len(members), "legs drawn": step,
                         "filled %": frame["filled %"].median(), "shared %": frame["shared %"].median()})
    return pd.DataFrame(rows).set_index("legs of tour")


def legs_effect(tours: pd.DataFrame, metrics: list[str]) -> pd.DataFrame:
    """Each number against legs and against corridor width, between tours. A
    number free of the amount of tracks has a correlation near 0 with legs."""
    rows = []
    for version, part in tours.groupby("version"):
        doublings = np.log2(part.legs.astype(float))
        for metric in metrics:
            known = part[metric].notna()
            slope = np.polyfit(doublings[known], part.loc[known, metric], 1)[0]
            rows.append({"number": metric, "version": version,
                         "rank corr with legs": part.legs.corr(part[metric], method="spearman"),
                         "rank corr with mean width": part["mean width m"].corr(part[metric], method="spearman"),
                         "change per doubling of legs": slope})
    return pd.DataFrame(rows).set_index("number")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m corridor_validation.corridor_validation_against_tracks",
                                     description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=OUT, help=f"folder to write (default {OUT})")
    parser.add_argument("--tours", type=int, nargs="+", help="only these TOUR_IDs")
    parser.add_argument("--no-maps", action="store_true", help="skip the PNG per tour")
    parser.add_argument("--no-scopes", action="store_true", help="skip scoring all tracks around each corridor")
    args = parser.parse_args()

    index = pd.read_csv(CORRIDOR_DIR / "index.csv", encoding="utf-8-sig").set_index("TOUR_ID")
    every_leg = gpd.read_file(GDB, layer=LAYER, columns=["TOUR_ID"])
    every_leg = every_leg[~every_leg.geometry.is_empty & every_leg.geometry.notna()]
    legs = every_leg[every_leg.TOUR_ID.notna()].copy()
    legs["TOUR_ID"] = legs.TOUR_ID.astype(int)
    stale = sorted(set(legs.TOUR_ID) - set(index.index))
    if stale:
        print(f"  TOUR_IDs {stale} have no corridor in {CORRIDOR_DIR.name}/index.csv - "
              f"run validation_corridors first; skipped")
    if args.tours:
        index = index.loc[[t for t in args.tours if t in index.index]]

    floor, bounds, rgba = style_classes()
    print(f"corridor = value > {floor:g}, the part {STYLE.name} draws")
    slope = Raster(paths.layer("slope"))
    pra = Raster(paths.source("pra"), fill=0.0)      # -128 = no release area, an answer
    lines = routes()
    if not args.no_scopes:
        uphill = every_leg.geometry.values
        downhill = gpd.read_file(UP_DOWN, layer="downhill", columns=["track_fid"]).geometry.values
        uphill_tree, downhill_tree = shapely.STRtree(uphill), shapely.STRtree(downhill)
    maps = args.out / "maps"
    maps.mkdir(parents=True, exist_ok=True)

    rows, raw_rows, curves, scope_rows, run_frames, untracked_frames, panels_by_tour = [], [], [], [], [], [], {}
    for tour_id, tour in index.iterrows():
        geoms = legs.geometry.values[legs.TOUR_ID.values == tour_id]
        if not len(geoms):
            continue
        panels = []
        for version, folder in VERSIONS.items():
            tif = tour.no_tracks_tif if version == "no_tracks" else tour.chosen_tif
            if not isinstance(tif, str) or not tif:
                continue
            corridor = Corridor(CORRIDOR_DIR / tif, floor)
            route = route_for(version, tour, lines)
            rng = np.random.default_rng((DRAW_SEED, int(tour_id)))
            numbers, raw, p, curve = score(tour, corridor, route, np.asarray(geoms), slope, pra, rng)
            curves.append(curve.assign(TOUR_ID=tour_id, version=version, legs=len(geoms)))
            rows.append({"TOUR_ID": tour_id, "version": version, "name": tour.TOUR_NAME,
                         "region": tour.region, "colour": tour.colour, "corridor_id": tour.corridor_id,
                         **numbers})
            raw_rows += [{"TOUR_ID": tour_id, "version": version, "colour": tour.colour, "set": s, **r}
                         for s, r in raw.items()]
            run_frames.append(runs(tour_id, version, p))
            if p["untracked"].any():
                masked = np.where(p["untracked"], 1.0, config.NODATA).astype(np.float32)
                geom = shapely.from_wkb(bytes(footprint(masked, corridor.transform,
                                                         corridor.projection).ExportToWkb()))
                untracked_frames.append(gpd.GeoDataFrame(
                    {"TOUR_ID": [tour_id], "version": [version],
                     "area_km2": [p["untracked"].sum() * corridor.cell_m2 / 1e6]}, geometry=[geom]))
            panels.append((version, corridor, route, p, numbers))
            if not args.no_scopes:
                area = corridor_area(corridor)
                up = uphill[uphill_tree.query(area, predicate="intersects")]
                down = downhill[downhill_tree.query(area, predicate="intersects")]
                for number, (scope, tracks) in enumerate(zip(SCOPES, (geoms, up, np.concatenate([up, down]))), start=1):
                    cut = cut_to(np.asarray(tracks), area)
                    if not len(cut):
                        continue
                    rng = np.random.default_rng((DRAW_SEED, int(tour_id), number))
                    scored = score(tour, corridor, route, cut, slope, pra, rng)[0]
                    scope_rows.append({"TOUR_ID": tour_id, "version": version, "scope": scope, "name": tour.TOUR_NAME,
                                       "region": tour.region, "colour": tour.colour, **scored})
        n = {v: r for v, _, _, _, r in panels}
        print(f"  {tour_id:3d} {tour.TOUR_NAME[:22]:22s} " + "  ".join(
            f"{v}: cov {r['coverage %']:5.1f}% filled {r['filled %']:5.1f}% "
            f"@{FILL_AT} {r[f'filled @{FILL_AT} legs %']:5.1f}% AUC {r['AUC']:.2f}" for v, r in n.items()))
        panels_by_tour[tour_id] = panels

    tours = pd.DataFrame(rows)
    if tours.empty:
        raise SystemExit("no tours to score")
    if not args.no_maps:
        no_tracks_cov = tours[tours.version == "no_tracks"].set_index("TOUR_ID")["coverage %"].sort_values()
        for rank, tour_id in enumerate(no_tracks_cov.index, start=1):
            stem = Path(index.loc[tour_id].no_tracks_tif).stem
            map_tour(maps / f"{rank:02d}_{stem}.png", index.loc[tour_id], panels_by_tour[tour_id],
                     bounds, rgba, slope)
        print(f"  {len(no_tracks_cov)} maps in {maps}")

    fill = ["filled %", f"filled @{FILL_AT} legs %", "shared %", f"shared @{FILL_AT} legs %", "half of passes in %"]
    key = ["coverage %", *fill, "untracked %", "tracks outside: steep 30°+ %", "corridor untracked: steep 30°+ %",
           "corridor untracked: PRA %", "tracks in best 25% %", "AUC", "to line median m", "to line p90 m"]
    compare = tours.pivot(index="TOUR_ID", columns="version", values=key)
    compare.columns = [f"{m} [{v}]" for m, v in compare.columns]
    compare = compare[[f"{m} [{v}]" for m in key for v in VERSIONS if f"{m} [{v}]" in compare.columns]]
    compare.insert(0, "name", tours.drop_duplicates("TOUR_ID").set_index("TOUR_ID").name)
    compare.insert(1, "colour", tours.drop_duplicates("TOUR_ID").set_index("TOUR_ID").colour)

    summary = summarise(tours)
    terrain_t = pool_terrain(raw_rows)
    curves_t = pd.concat(curves)[["TOUR_ID", "version", "legs", "legs drawn", "filled %", "filled sd", "shared %"]]
    by_legs = fill_by_legs(tours, curves_t)
    effect = legs_effect(tours, ["coverage %", *fill, f"tracked band @{FILL_AT} m", "tracks in best 25% %", "AUC",
                                 "to line median m",
                                 "to line p90 m", "mean width m", "corridor km2"])
    print("\nMedian over tours")
    print(summary.loc["all"].set_index("version")[key].T.to_string(float_format=lambda v: f"{v:7.2f}"))
    print("\nFill as legs are added, median of tours grouped by their legs")
    print(by_legs.reset_index().pivot_table(index=["version", "legs of tour"], columns="legs drawn",
                                            values="filled %", sort=False).to_string(float_format=lambda v: f"{v:6.1f}"))
    print("\nEach number against legs and corridor width")
    print(effect.to_string(float_format=lambda v: f"{v:7.2f}"))
    print("\nTerrain, all tours pooled")
    print(terrain_t.loc["all"].to_string(float_format=lambda v: f"{v:7.1f}"))

    sheets = {"compare": compare, "tours": tours.set_index("TOUR_ID"), "summary": summary, "terrain": terrain_t,
              "fill_curves": curves_t.set_index("TOUR_ID"), "fill_by_legs": by_legs, "legs_effect": effect}
    if scope_rows:
        scopes = pd.DataFrame(scope_rows)
        by_scope = scope_summary(scopes)
        print("\nThe same corridors against all tracks around them, medians")
        print(by_scope[["legs", "coverage %", "filled %", f"filled @{FILL_AT} legs %", f"shared @{FILL_AT} legs %",
                        "tracks in best 25% %", "AUC", "to line median m"]].to_string(float_format=lambda v: f"{v:7.2f}"))
        sheets |= {"track_scopes": scopes.set_index("TOUR_ID"), "scope_summary": by_scope}
    write(args.out / f"{OUT.name}.xlsx", sheets)
    gpkg = args.out / f"{OUT.name}.gpkg"
    gpkg.unlink(missing_ok=True)
    crs = legs.crs
    pd.concat(run_frames).set_crs(crs).to_file(gpkg, layer="track_runs")
    if untracked_frames:
        pd.concat(untracked_frames).set_crs(crs).to_file(gpkg, layer="corridor_untracked")
    print(gpkg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

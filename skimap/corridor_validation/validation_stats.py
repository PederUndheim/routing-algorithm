"""What the ski tours assigned so far in uphill_working cover, next to the
final corridors (the final set after Korridorjustering, see final_corridors.py).

A tour here is every leg in uphill_working sharing one TOUR_ID - legs not
yet assigned are left out. Three questions:

- where are they: tours per NVE region, against corridors per region. A
  tour's region is the one holding most of its uphill length, the same
  rule a corridor's region follows (by most of its route).
- which corridors do they test: a corridor is related to a tour when at
  least RELATED_SHARE of the tour's uphill length lies inside the
  corridor's footprint. Several routes up one mountain give several
  related corridors; the primary one is the corridor holding the most.
  The ATES class (colour) of those, against all corridors.
- are those corridors like the rest: a corridor is tested when it is some
  tour's primary one. Tested against all corridors on route length, area,
  top height and climb along the route (DEM), uphill km recorded inside
  the footprint (all of uphill_working, assigned or not), width and model.

Read-only on the geodatabase, so it can run with the layer open in ArcGIS
(the numbers are as of the last saved edit). From skimap/:

    python -m corridor_validation.validation_stats

Prints the tables and writes them to data/validation_data/validation_stats.xlsx,
one sheet each, plus one row per tour. In the region and ATES tables,
"tours - corridors %" is the over (+) or under (-) representation in
percentage points, "tested of corridors %" how far that row's corridors are
covered.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from osgeo import gdal

from corridor_validation import final_corridors
from corridor_validation.make_working_layer import GDB, LAYER
from corridor_validation.up_down_tracks import VALIDATION
from skimap import paths

# Since 2026-12-03 the final set after Korridorjustering (final_corridors.py),
# not corridors_final as the review left it.
CORRIDORS = final_corridors.FINAL
OUT = VALIDATION / "validation_stats.xlsx"

RELATED_SHARE = 0.25     # of a tour's uphill length inside a corridor
COLOURS = ("green", "blue", "red", "black")
OTHER = "other"          # outside every region, as in corridors_final
MIXED = "mixed"          # merged corridor whose pieces differ
HEIGHT_STEP_M = 50.0     # DEM sample spacing along a route
MEASURES = {"route km": "length_km", "corridor km2": "area_km2", "top m": "top_m",
            "climb m": "climb_m", "uphill km inside": "uphill_km"}
TRACK_BINS = (0.0, 10.0, 50.0, 100.0, 250.0, 500.0, 1000.0, np.inf)


def load_tours() -> gpd.GeoDataFrame:
    legs = gpd.read_file(GDB, layer=LAYER, columns=["TOUR_ID", "TOUR_NAME", "track_fid"])
    print(f"{LAYER}: {legs.TOUR_ID.notna().sum():,} of {len(legs):,} uphill legs assigned to a tour")
    legs = legs[legs.TOUR_ID.notna()].copy()
    legs["TOUR_ID"] = legs.TOUR_ID.astype(int)
    legs["length_m"] = legs.length
    return legs.reset_index(drop=True)


def length_inside(legs: gpd.GeoDataFrame, polygons: gpd.GeoDataFrame, key: str) -> pd.DataFrame:
    """Uphill metres per (TOUR_ID, polygon `key`), for every pair that meets."""
    pairs = gpd.sjoin(legs[["TOUR_ID", "geometry"]], polygons[[key, "geometry"]], predicate="intersects")
    inside = shapely.intersection(legs.geometry.values[pairs.index],
                                  polygons.geometry.values[pairs.index_right])
    pairs = pd.DataFrame({"TOUR_ID": pairs.TOUR_ID.values, key: pairs[key].values,
                          "inside_m": shapely.length(inside)})
    return pairs.groupby(["TOUR_ID", key], as_index=False).inside_m.sum()


def per_tour(legs: gpd.GeoDataFrame, regions: gpd.GeoDataFrame,
             corridors: gpd.GeoDataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    tours = legs.groupby("TOUR_ID").agg(
        name=("TOUR_NAME", lambda s: s.mode().iat[0] if s.notna().any() else ""),
        names=("TOUR_NAME", lambda s: sorted(set(s.dropna()))),
        legs=("track_fid", "size"),
        recordings=("track_fid", "nunique"),
        uphill_m=("length_m", "sum"),
    )

    by_region = length_inside(legs, regions, "region")
    best = by_region.sort_values("inside_m", ascending=False).drop_duplicates("TOUR_ID")
    tours["region"] = best.set_index("TOUR_ID").region.reindex(tours.index).fillna(OTHER)

    shares = length_inside(legs, corridors, "corridor_id")
    shares["share"] = shares.inside_m / tours.uphill_m.reindex(shares.TOUR_ID).values
    shares = shares[shares.share >= RELATED_SHARE].merge(corridors[["corridor_id", "colour", "region"]])
    shares = shares.sort_values(["TOUR_ID", "share"], ascending=[True, False])
    primary = shares.drop_duplicates("TOUR_ID").set_index("TOUR_ID")
    tours["corridor"] = primary.corridor_id.reindex(tours.index).astype("Int64")
    tours["colour"] = primary.colour.reindex(tours.index)
    tours["corridor_region"] = primary.region.reindex(tours.index)
    tours["share_inside"] = primary.share.reindex(tours.index)
    tours["related"] = shares.groupby("TOUR_ID").apply(
        lambda g: ", ".join(f"{c} ({col} {s:.0%})" for c, col, s in zip(g.corridor_id, g.colour, g.share)),
        include_groups=False).reindex(tours.index).fillna("")
    tours["n_related"] = shares.groupby("TOUR_ID").size().reindex(tours.index).fillna(0).astype(int)
    tours["uphill_km"] = tours.pop("uphill_m") / 1000.0
    return tours, shares


def route_heights(routes: gpd.GeoDataFrame) -> pd.DataFrame:
    """Highest point and height gained along each corridor's route, per corridor_id."""
    ds = gdal.Open(str(paths.source("dem")))
    band = ds.GetRasterBand(1)
    nodata = band.GetNoDataValue()
    x0, dx, _, y0, _, dy = ds.GetGeoTransform()
    rows = []
    for corridor_id, line in zip(routes.corridor_id, routes.geometry):
        points = shapely.line_interpolate_point(line, np.arange(0.0, line.length, HEIGHT_STEP_M))
        px = np.floor((shapely.get_x(points) - x0) / dx).astype(int)
        py = np.floor((shapely.get_y(points) - y0) / dy).astype(int)
        left, top = int(px.min()), int(py.min())
        window = band.ReadAsArray(left, top, int(px.max()) - left + 1, int(py.max()) - top + 1)
        heights = window[py - top, px - left].astype(float)
        heights = heights[heights != nodata]
        rows.append((corridor_id, heights.max(), heights.max() - heights.min()))
    return pd.DataFrame(rows, columns=["corridor_id", "top_m", "climb_m"]).groupby("corridor_id").max()


def uphill_km_inside(corridors: gpd.GeoDataFrame) -> pd.Series:
    """Uphill km recorded inside each corridor's footprint, every leg counted."""
    legs = gpd.read_file(GDB, layer=LAYER, columns=["track_fid"])
    pairs = gpd.sjoin(legs[["geometry"]], corridors[["corridor_id", "geometry"]], predicate="intersects")
    inside = shapely.intersection(legs.geometry.values[pairs.index],
                                  corridors.geometry.values[pairs.index_right])
    km = pd.Series(shapely.length(inside) / 1000.0).groupby(pairs.corridor_id.values).sum()
    return km.reindex(corridors.corridor_id).fillna(0.0)


def one_or_mixed(values: str) -> str:
    """The single value of a comma-joined column, or MIXED when a merge's pieces differ."""
    parts = set(values.split(","))
    return parts.pop() if len(parts) == 1 else MIXED


def corridor_measures(corridors: gpd.GeoDataFrame, routes: gpd.GeoDataFrame) -> pd.DataFrame:
    """One row per corridor_id: what it is compared on."""
    measures = corridors.drop(columns="geometry").set_index("corridor_id")
    measures["length_km"] = measures.pop("length_m") / 1000.0
    measures["area_km2"] = corridors.area.values / 1e6
    measures = measures.join(route_heights(routes))
    measures["uphill_km"] = uphill_km_inside(corridors)
    measures["width"] = measures.pop("widths").map(one_or_mixed)
    measures["model"] = measures.pop("models").map(one_or_mixed)
    return measures


def with_pct(counts: pd.Series, name: str) -> pd.DataFrame:
    counts = counts.fillna(0).astype(int)
    total = counts.sum()
    return pd.DataFrame({f"{name}": counts, f"{name} %": counts / total * 100.0 if total else 0.0})


def with_total(table: pd.DataFrame) -> pd.DataFrame:
    counts = [c for c in table.columns if not c.endswith("%")]
    table.loc["Total"] = table.sum()
    return table.astype({c: int for c in counts})


def with_coverage(table: pd.DataFrame, corridors: str) -> pd.DataFrame:
    """Over/under representation and share of corridors tested, on a table with its Total row."""
    table["tours - corridors %"] = (table["tours %"] - table[f"{corridors} %"]).round(6) + 0.0     # no -0.0
    table["tested of corridors %"] = table["tested"] / table[corridors] * 100.0
    table["related of corridors %"] = table["related"] / table[corridors] * 100.0
    return table


def region_order(regions: gpd.GeoDataFrame) -> list[str]:
    return list(regions.sort_values("region_rank").region) + [OTHER]


def region_table(tours: pd.DataFrame, shares: pd.DataFrame, corridors: gpd.GeoDataFrame,
                 regions: gpd.GeoDataFrame) -> pd.DataFrame:
    order = region_order(regions)
    table = pd.concat([
        with_pct(tours.region.value_counts().reindex(order), "tours"),
        with_pct(tours.groupby("region").legs.sum().reindex(order), "legs"),
        with_pct(corridors.region.value_counts().reindex(order), "corridors"),
        tours.groupby("corridor_region").corridor.nunique().reindex(order).fillna(0).astype(int).rename("tested"),
        shares.drop_duplicates("corridor_id").region.value_counts().reindex(order).fillna(0).astype(int).rename("related"),
    ], axis=1)
    table = table[(table.tours > 0) | (table.corridors > 0)]
    return with_coverage(with_total(table), "corridors").rename_axis("region")


def colour_table(tours: pd.DataFrame, shares: pd.DataFrame, corridors: gpd.GeoDataFrame) -> pd.DataFrame:
    order = list(COLOURS) + ["none"]
    related = shares.drop_duplicates("corridor_id").colour
    table = pd.concat([
        with_pct(tours.colour.fillna("none").value_counts().reindex(order), "tours"),
        with_pct(related.value_counts().reindex(order), "related"),
        with_pct(corridors.colour.value_counts().reindex(order), "all corridors"),
        tours.groupby("colour").corridor.nunique().reindex(order).fillna(0).astype(int).rename("tested"),
    ], axis=1)
    table = table[table.sum(axis=1) > 0]
    return with_coverage(with_total(table), "all corridors").rename_axis("colour")


def region_colour_table(tours: pd.DataFrame, corridors: gpd.GeoDataFrame, regions: gpd.GeoDataFrame) -> pd.DataFrame:
    """Tested corridors beside all corridors, per region and class."""
    order = [r for r in region_order(regions) if r in set(corridors.region)]
    tested = tours.groupby(["corridor_region", "colour"]).corridor.nunique().unstack(fill_value=0)
    every = corridors.groupby(["region", "colour"]).size().unstack(fill_value=0)
    table = pd.DataFrame(index=order)
    for colour in COLOURS:
        table[f"{colour} tested"] = tested[colour].reindex(order).fillna(0).astype(int)
        table[f"{colour} all"] = every[colour].reindex(order).fillna(0).astype(int)
    return with_total(table).rename_axis("region")


def measure_table(measures: pd.DataFrame, tested: pd.Index, related: pd.Index) -> pd.DataFrame:
    """Quartiles of each measure, tested corridors against all, overall and per class."""
    rows = {}
    for group in ("all classes", *COLOURS):
        every = measures if group == "all classes" else measures[measures.colour == group]
        for label, col in MEASURES.items():
            values = every[every.index.isin(tested)][col]
            rows[f"{label}, {group}"] = {
                "tested q25": values.quantile(0.25), "tested median": values.median(),
                "tested q75": values.quantile(0.75),
                "related median": every[every.index.isin(related)][col].median(),
                "all q25": every[col].quantile(0.25), "all median": every[col].median(),
                "all q75": every[col].quantile(0.75),
            }
    return pd.DataFrame(rows).T.round(1).rename_axis("measure")


def class_table(measures: pd.DataFrame, tested: pd.Index, related: pd.Index, col: str,
                order: list[str]) -> pd.DataFrame:
    """Tested, related and all corridors by one categorical column of `measures`."""
    table = pd.concat([
        with_pct(measures[measures.index.isin(tested)][col].value_counts().reindex(order), "tested"),
        with_pct(measures[measures.index.isin(related)][col].value_counts().reindex(order), "related"),
        with_pct(measures[col].value_counts().reindex(order), "all corridors"),
    ], axis=1)
    return with_total(table).rename_axis(col)


def track_use_table(measures: pd.DataFrame, tested: pd.Index) -> pd.DataFrame:
    """Corridors by uphill km recorded inside them, tested against all."""
    labels = [f"{low:.0f}-{high:.0f}" if np.isfinite(high) else f"{low:.0f}+"
              for low, high in zip(TRACK_BINS, TRACK_BINS[1:])]
    bins = pd.cut(measures.uphill_km, TRACK_BINS, right=False, labels=labels)
    table = with_total(pd.concat([
        with_pct(bins[measures.index.isin(tested)].value_counts().reindex(labels), "tested"),
        with_pct(bins.value_counts().reindex(labels), "all corridors"),
    ], axis=1))
    table["tested of corridors %"] = table["tested"] / table["all corridors"] * 100.0
    return table.rename_axis("uphill km inside")


def show(title: str, table: pd.DataFrame) -> None:
    pct = [c for c in table.columns if c.endswith("%")]
    print(f"\n{title}\n")
    print(table.to_string(formatters={c: "{:5.1f}".format for c in pct}))


def write(out: Path, sheets: dict[str, pd.DataFrame]) -> None:
    try:
        with pd.ExcelWriter(out, engine="openpyxl") as writer:
            for name, table in sheets.items():
                table.to_excel(writer, sheet_name=name)
                sheet = writer.sheets[name]
                for col, header in enumerate([table.index.name or ""] + list(table.columns), start=1):
                    cells = sheet.iter_rows(min_col=col, max_col=col, values_only=True)
                    width = max(len(f"{v:.1f}" if isinstance(v, float) else str(v)) for (v,) in cells)
                    sheet.column_dimensions[sheet.cell(1, col).column_letter].width = min(width + 2, 80)
                    if str(header).endswith("%") or header in ("share_inside", "uphill_km", "length_km", "top_m",
                                                               "climb_m", "corridor_uphill_km"):
                        for (cell,) in sheet.iter_rows(min_row=2, min_col=col, max_col=col):
                            cell.number_format = "0.0" if header != "share_inside" else "0%"
    except PermissionError:
        raise SystemExit(f"\n{out} is open (in Excel?); close it and run again")
    print(f"\n{out}")


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m corridor_validation.validation_stats",
                                     description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=OUT, help=f"Excel file to write (default {OUT})")
    args = parser.parse_args()

    legs = load_tours()
    regions = final_corridors.load("regions")
    corridors = final_corridors.load("corridors",
                                     columns=["corridor_id", "region", "colour", "models", "widths", "length_m"])
    routes = final_corridors.load("routes", columns=["corridor_id"])
    tours, shares = per_tour(legs, regions, corridors)
    measures = corridor_measures(corridors, routes)
    tested = pd.Index(tours.corridor.dropna().astype(int).unique())
    related = pd.Index(shares.corridor_id.unique())
    tours = tours.join(measures[["length_km", "top_m", "climb_m", "uphill_km", "width", "model"]]
                       .rename(columns={"uphill_km": "corridor_uphill_km"}), on="corridor")
    print(f"{len(tours)} tours, {tours.recordings.sum():,} recordings, {tours.uphill_km.sum():,.0f} km uphill")
    print(f"{len(tested)} tested corridors, {len(related)} related, of {len(corridors)}")

    regions_t = region_table(tours, shares, corridors, regions)
    colours_t = colour_table(tours, shares, corridors)
    region_colours_t = region_colour_table(tours, corridors, regions)
    measures_t = measure_table(measures, tested, related)
    tracks_t = track_use_table(measures, tested)
    widths = sorted(set(measures.width) - {MIXED}, key=lambda w: float(w.rstrip("%")))
    widths_t = class_table(measures, tested, related, "width", [*widths, MIXED])
    models_t = class_table(measures, tested, related, "model", list(measures.model.value_counts().index))
    show("Per region: assigned tours and their legs, against all final corridors", regions_t)
    show(f"ATES class (corridor colour): each tour by its primary corridor, every corridor related to "
         f"a tour (>= {RELATED_SHARE:.0%} of its uphill length inside), against all final corridors", colours_t)
    show("Per region and class: tested corridors, against all final corridors", region_colours_t)
    show("Measures: quartiles of the tested corridors, median of the related, quartiles of all", measures_t)
    show("Track use: corridors by uphill km recorded inside them", tracks_t)
    show("Width: tested and related corridors, against all", widths_t)
    show("Model: tested and related corridors, against all", models_t)

    for tid, row in tours[tours.names.map(len) > 1].iterrows():
        print(f"  note: TOUR_ID {tid} has more than one TOUR_NAME: {', '.join(row.names)}")
    for tid, row in tours[tours.corridor.isna()].iterrows():
        print(f"  note: TOUR_ID {tid} ({row['name']}) has no corridor holding >= {RELATED_SHARE:.0%} of it")
    off = tours[tours.corridor.notna() & (tours.region != tours.corridor_region)]
    for tid, row in off.iterrows():
        print(f"  note: TOUR_ID {tid} ({row['name']}) lies in {row.region}, "
              f"its corridor {row.corridor} in {row.corridor_region}")

    tour_sheet = tours.drop(columns="names")[["name", "region", "legs", "recordings", "uphill_km", "corridor",
                                              "colour", "share_inside", "n_related", "related", "length_km",
                                              "top_m", "climb_m", "corridor_uphill_km", "width", "model"]]
    write(args.out, {"regions": regions_t, "ates": colours_t, "region_ates": region_colours_t,
                     "measures": measures_t, "track_use": tracks_t, "width": widths_t, "model": models_t,
                     "tours": tour_sheet})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

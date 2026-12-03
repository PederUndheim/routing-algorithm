"""The overlap rules as three settings, and how a case is drawn under them.

A configuration is
    reach  how far outside an easier corridor's solid band a shared trail
           still fades the harder one: 0 = only under it, None = along the
           whole shared stretch (the classic rule) - overlap.blend's fade_reach_m
    rim    then, harder strips thinner than this many metres lying beside an
           easier band are removed (0 = off); what is wider - a lobe - stays
    share  who gets ground two corridors still both cover (past a split, or
           where a harder one is never on a shared track):
             "tett"  the easier wins wherever it is solid (overlap.blend's
                     easier_priority, today's rule)
             "fast"  the easier wins out to where it is fully coloured (its
                     ramp is opaque from 0.15); below that, the old rule
             "nesten" the same down to 0.10 (84 % opaque in the ramp)
             "kant"  the easier wins all the way out to its visible edge
                     (0.05, its faint 42 % ring included); the harder only
                     shows where it is alone
             "naer"  the corridor whose ROUTE is nearest wins

The corridors, classes and route lines are the interim final map's
(adjust_app.final_map), read tolerantly: a corridor still being worked on in
Justering is left out and named.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np
from osgeo import gdal, ogr, osr
from scipy.ndimage import binary_opening, distance_transform_edt

from adjust_app import final_map
from skimap import config, overlap, paths
from skimap.corridor_review import render

gdal.UseExceptions()
ogr.UseExceptions()

OUT = paths.DATA / "overlap_review"
P = float(config.PIXEL_SIZE)
FLOOR = float(config.OVERLAP["priority_floor"])
SEAM = float(config.OVERLAP["seam_m"])

# The page's two buttons; the first is finished, the second still purple.
MEETINGS = {"m20261123": "Møte 1 · 23. nov", "m20261130": "Møte 2 · 30. nov"}

REACH_STEPS: list[Optional[float]] = [0.0, 50.0, 100.0, 250.0, 500.0, None]
RIM_STEPS: list[float] = [0.0, 50.0, 100.0, 150.0, 200.0]

# Bottom to top, as app.corridor_tiles draws the classes; the raw overlap has
# the easier on top, since that is what the harder one has to give way to.
DRAW_ORDER = ("purple", "green", "blue", "red", "black")
RAW_ORDER = ("purple", "black", "red", "blue", "green")
MAX_PNG = 2000


SHARE_SUFFIX = {"tett": "", "fast": "-e15", "nesten": "-e10", "kant": "-e", "naer": "-n"}
# How far out an easier corridor claims ground in the edge modes: its weighted
# membership must be at least this. None: wherever its ramp draws at all.
# The class ramps are transparent to 0.05, 42 % opaque to 0.10, 84 % to 0.15
# (black: 84 % already from 0.05) and opaque above.
CLAIM_FROM = {"fast": 0.15, "nesten": 0.10, "kant": None}


@dataclass(frozen=True)
class Config:
    reach: Optional[float]
    rim: float
    share: str = "tett"

    @property
    def key(self) -> str:
        return f"f{'all' if self.reach is None else int(self.reach)}-k{int(self.rim)}{SHARE_SUFFIX[self.share]}"

    @staticmethod
    def parse(key: str) -> "Config":
        m = re.fullmatch(r"f(all|\d{1,4})-k(\d{1,3})(-e15|-e10|-e|-n)?", key or "")
        if not m:
            raise ValueError(f"ugyldig konfigurasjon {key!r}")
        reach = None if m.group(1) == "all" else float(m.group(1))
        rim = float(m.group(2))
        if reach not in REACH_STEPS or rim not in RIM_STEPS:
            raise ValueError(f"ukjent konfigurasjon {key!r}")
        return Config(reach, rim, {v: k for k, v in SHARE_SUFFIX.items()}[m.group(3) or ""])


# Named starting points, in button order. All of them let the easier keep its
# band nearly out to its edge (share "nesten", the user's wish 11-27: the
# easier as far out as it can go without a see-through rim between the two);
# the other share settings are an N-press away.
PRESETS: list[tuple[str, str, Config, str]] = [
    ("A", "Klassisk", Config(None, 0.0, share="nesten"),
     "Felles linje toner ut den vanskeligere langs hele den delte strekningen, også det den har utenfor den "
     "lettere. Der rutene følger samme spor vises bare den letteste."),
    ("B", "Bare under lettere", Config(0.0, 0.0, share="nesten"),
     "Den vanskeligere tones bare ut der en lettere dekker den (som interim-kartet), men den lettere får "
     "sitt bånd nesten helt ut til kanten."),
    ("C", "100 m utenfor", Config(100.0, 0.0, share="nesten"),
     "Tones ut under og inntil 100 m utenfor det tette av den lettere, så mykt tilbake."),
    ("D", "250 m utenfor", Config(250.0, 0.0, share="nesten"), "Som C, men 250 m."),
    ("E", "Fjern smale kanter", Config(0.0, 100.0, share="nesten"),
     "Som B, og så fjernes vanskeligere striper smalere enn 100 m inntil et lettere bånd; lober står."),
]


# --- the corridors ---------------------------------------------------------


def _legs() -> dict[int, list[list[tuple[float, float]]]]:
    """final_map._legs, leaving out a leg with no line yet (a tour not routed)."""
    out: dict[int, list[tuple[int, list]]] = {}
    ds = ogr.Open(str(final_map.FINAL / "korridorer.gpkg"))
    for f in ds.GetLayerByName("legger"):
        g = f.GetGeometryRef()
        if g is not None and g.GetPointCount() >= 2:
            out.setdefault(f.GetField("korridor"), []).append((f.GetField("tur"), g.GetPoints()))
    return {cid: [pts for _, pts in sorted(legs)] for cid, legs in out.items()}


def plan() -> tuple[dict[int, overlap.Line], dict[int, Path], dict[int, Optional[str]], list[str]]:
    """As adjust_app.final_map.plan - same shapes, classes and lines - but a
    corridor still being worked on in Justering is left out and named.
    Returns lines, tifs, meeting per corridor, what was left out."""
    final = json.loads((final_map.FINAL / "korridorer.json").read_text(encoding="utf-8"))
    inputs = final_map.inputs_module.load()
    routes, legs = final_map._routes(), _legs()
    lines, tifs, meetings, left_out = {}, {}, {}, []
    for c in final["corridors"]:
        cid = c["id"]
        meeting = inputs.corridors[c["from"]].meeting if c["from"] in inputs.corridors else None
        try:
            colour, _ = final_map.colour_of(c, meeting)
        except SystemExit as e:
            left_out.append(f"{cid}: {e}")
            continue
        if meeting in final_map.PENDING_MEETINGS:
            tif = paths.CORRIDORS_FINAL / "corridors" / f"{cid:04d}.tif"
        elif c.get("tif"):
            tif = final_map.FINAL / c["tif"]
        else:
            left_out.append(f"{cid}: ingen tif ennå ({'; '.join(c.get('checks') or [])})")
            continue
        if c["madeFrom"] == "corridors_final" and c["from"] == cid and cid in routes:
            lines[cid] = overlap.make_line(cid, colour, routes[cid])
        elif cid in legs and len(legs[cid]) == len(c["legs"]):
            lines[cid] = final_map._line(cid, colour, legs[cid])
        else:
            left_out.append(f"{cid}: ikke alle turene har linje ennå")
            continue
        if not tif.is_file():
            left_out.append(f"{cid}: mangler {tif}")
            continue
        tifs[cid], meetings[cid] = tif, meeting
    return lines, tifs, meetings, left_out


class World:
    """Everything a case needs, loaded once: lines, rasters, weights."""

    def __init__(self) -> None:
        lines, tifs, self.meetings, self.left_out = plan()
        fids = sorted(set(lines) & set(tifs))
        self.lines = {f: lines[f] for f in fids}
        self.tifs = {f: tifs[f] for f in fids}
        self.boxes = {f: overlap.extent(self.tifs[f]) for f in fids}
        self.weights = overlap.weights(self.lines)
        self.top = max(l.severity for l in self.lines.values() if l.colour != overlap.PENDING)
        self._lock = threading.Lock()
        self._cache: dict[tuple, "Scene"] = {}

    def scene(self, h: int, window: list[float]) -> "Scene":
        """The corridors on one case's window (the last few kept)."""
        key = (h, *window)
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        win = overlap.Window(window[0], window[1], int(window[2]), int(window[3]), P)
        arrays = {}
        for f in self.tifs:
            if intersect(self.boxes[f], win.bounds):
                a = overlap.read(win, self.tifs[f])
                if (a > 0.0).any():
                    arrays[f] = a
        s = Scene(self, h, win, arrays)
        with self._lock:
            if len(self._cache) >= 4:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = s
        return s


def intersect(a, b):
    x0, y0, x1, y1 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


# --- the rules ----------------------------------------------------------------


def trim_rims(severity: np.ndarray, value: np.ndarray, arrays: dict[int, np.ndarray],
              lines: dict[int, overlap.Line], width_m: float) -> None:
    """In place: a harder class's strips thinner than width_m, lying within
    width_m of a solid easier band, go to the strongest easier corridor there
    (or to nothing). What survives a morphological opening of that width is
    ground of the harder corridor's own - a lobe - and stays."""
    r = max(1, int(round(width_m / 2.0 / P)))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disk = (xx * xx + yy * yy) <= r * r
    for s in sorted({lines[f].severity for f in arrays}):
        harder = severity == s
        gentle = [f for f in arrays if lines[f].severity < s]
        if not harder.any() or not gentle:
            continue
        stack = np.stack([arrays[f] for f in gentle])
        best_i = stack.argmax(axis=0)
        g_val = stack.max(axis=0)
        g_sev = np.array([lines[f].severity for f in gentle], dtype=np.int8)[best_i]
        solid = g_val >= FLOOR
        if not solid.any():
            continue
        thin = harder & ~binary_opening(harder, structure=disk)
        near = distance_transform_edt(~solid) * P <= width_m
        remove = thin & near
        give = remove & (g_val > 0.0)
        severity[give], value[give] = g_sev[give], g_val[give]
        off = remove & ~give
        severity[off], value[off] = -1, 0.0


def blend_share(arrays: dict[int, np.ndarray], lines: dict[int, overlap.Line],
                line_weights: dict[int, np.ndarray], centres: tuple[np.ndarray, np.ndarray],
                reach: Optional[float], share: str) -> tuple[np.ndarray, np.ndarray]:
    """overlap.blend with another winner: (severity, membership) per cell.

    A tour's membership is weighted exactly as there - faded where an easier
    tour's line runs along its own (and, with `reach`, only that far outside
    the easier band) - so on a shared track the easiest shows. Then:

    "kant"/"nesten"/"fast": the easiest corridor whose weighted membership
    reaches CLAIM_FROM (for "kant": is visible at all) takes the cell, within
    one class the strongest. So an easier band keeps its shape out to that
    edge, and a harder one shows only past it. Unclaimed cells are -1 here;
    Scene.run gives them to the old rule.

    "naer": where more than one corridor is SOLID (>= priority_floor), the
    one whose route line is nearest takes the cell - each tour gets the
    ground it actually goes through, split down the middle between two
    routes. Where none is solid, the strongest fringe, the easier on a tie.
    """
    if share not in CLAIM_FROM and share != "naer":
        raise ValueError(f"ukjent deling {share!r}")
    claim_sev = np.full(centres[0].shape, -1, dtype=np.int8)
    claim_val = np.zeros(centres[0].shape, dtype=np.float32)
    cx, cy = centres
    shape = cx.shape
    floor = FLOOR
    solid_d = np.full(shape, np.inf, dtype=np.float32)
    solid_sev = np.full(shape, -1, dtype=np.int8)
    solid_val = np.zeros(shape, dtype=np.float32)
    fringe_sev = np.full(shape, -1, dtype=np.int8)
    fringe_val = np.zeros(shape, dtype=np.float32)
    gentler = np.zeros(shape, dtype=np.float32)
    so_far = np.zeros(shape, dtype=np.float32)
    distance: Optional[np.ndarray] = None
    current = None
    for fid in sorted(arrays, key=lambda f: (lines[f].severity, f)):
        line = lines[fid]
        if line.severity != current:
            gentler, current, distance = so_far.copy(), line.severity, None
        so_far = np.maximum(so_far, arrays[fid])
        rows, cols = np.nonzero(arrays[fid] > 0.0)
        if len(rows) == 0:
            continue
        d, index = line.tree.query(np.column_stack([cx[rows, cols], cy[rows, cols]]))
        weight = line_weights[fid][index]
        if reach is not None:           # as overlap.blend's fade_reach_m
            if reach <= 0.0:
                cover = np.clip(gentler[rows, cols] / max(floor, 1e-6), 0.0, 1.0)
            else:
                if distance is None:
                    solid = gentler >= floor
                    distance = (distance_transform_edt(~solid) * P if solid.any()
                                else np.full(shape, np.inf, dtype=np.float32))
                cover = 1.0 - overlap.smoothstep(distance[rows, cols] / float(reach))
            weight = 1.0 - (1.0 - weight) * cover
        w = (arrays[fid][rows, cols] * weight).astype(np.float32)
        d = d.astype(np.float32)

        if share in CLAIM_FROM:
            limit = CLAIM_FROM[share]
            seen = w > visible_from(line.colour) if limit is None else w >= max(limit, visible_from(line.colour))
            r, c, ws = rows[seen], cols[seen], w[seen]
            take = (claim_sev[r, c] == -1) | ((claim_sev[r, c] == line.severity) & (ws > claim_val[r, c]))
            claim_sev[r[take], c[take]] = line.severity
            claim_val[r[take], c[take]] = ws[take]
            continue

        is_solid = w >= floor
        r, c, ds, ws = rows[is_solid], cols[is_solid], d[is_solid], w[is_solid]
        take = ds < solid_d[r, c]       # strict: a tie stays with the gentler
        solid_d[r[take], c[take]] = ds[take]
        solid_sev[r[take], c[take]] = line.severity
        solid_val[r[take], c[take]] = ws[take]

        take = w > fringe_val[rows, cols]
        fringe_val[rows[take], cols[take]] = w[take]
        fringe_sev[rows[take], cols[take]] = line.severity

    if share in CLAIM_FROM:
        return claim_sev, claim_val
    has_solid = np.isfinite(solid_d)
    severity = np.where(has_solid, solid_sev, np.where(fringe_val > 0.0, fringe_sev, -1)).astype(np.int8)
    value = np.where(has_solid, solid_val, fringe_val).astype(np.float32)
    return severity, value


class Scene:
    """One case's window with its corridors read."""

    def __init__(self, world: World, h: int, win: overlap.Window, arrays: dict[int, np.ndarray]):
        self.world, self.h, self.win, self.arrays = world, h, win, arrays
        self.lines = {f: world.lines[f] for f in arrays}
        self.centres = win.centres()
        self.mine = arrays[h] > 0.0
        self.hsev = world.lines[h].severity
        under = np.zeros(win.shape, dtype=bool)
        for f, a in arrays.items():
            if self.lines[f].severity < self.hsev:
                under |= a >= FLOOR
        self.own = self.mine & ~under      # h's ground no easier band holds

    def run(self, cfg: Config) -> tuple[np.ndarray, np.ndarray]:
        severity, value = overlap.blend(self.arrays, self.lines, self.world.weights, self.centres,
                                        top_severity=self.world.top, fade_reach_m=cfg.reach)
        if cfg.share != "tett":
            sev, val = blend_share(self.arrays, self.lines, self.world.weights, self.centres,
                                   cfg.reach, cfg.share)
            # Below the claim limit (the easier's faint ring) the old rule decides.
            claimed = sev >= 0
            severity = np.where(claimed, sev, severity).astype(np.int8)
            value = np.where(claimed, val, value).astype(np.float32)
        if cfg.rim > 0.0:
            trim_rims(severity, value, self.arrays, self.lines, cfg.rim)
        return severity, value

    def metrics(self, severity: np.ndarray) -> dict[str, float]:
        shown = (severity == self.hsev) & self.mine
        return {"kept_pct": round(100.0 * float((shown & self.own).sum()) / max(int(self.own.sum()), 1), 1),
                "shown_ha": round(float(shown.sum()) * P * P / 1e4, 1)}

    def draw(self, cfg: Config, png: Path) -> dict[str, Any]:
        """cfg's picture to png; its bounds and metrics also beside it as .json."""
        severity, value = self.run(cfg)
        classes = overlap.soft_classes(severity, value, pixel_m=P, seam_m=SEAM)
        out = {"bounds": composite(self.win, classes, png), **self.metrics(severity)}
        png.with_suffix(".json").write_text(json.dumps(out), encoding="utf-8")
        return out

    def draw_raw(self, png: Path) -> dict[str, Any]:
        out = {"bounds": composite(self.win, overlap.stacked(self.arrays, self.lines), png, order=RAW_ORDER)}
        png.with_suffix(".json").write_text(json.dumps(out), encoding="utf-8")
        return out

    def outlines(self) -> dict[str, Any]:
        """Each corridor's outline as it is drawn on its own - where its ramp
        starts to show - so what a rule takes away is the ground inside an
        outline with no colour left."""
        features = []
        for f, a in self.arrays.items():
            colour = self.lines[f].colour
            geom = outline(self.win, a > visible_from(colour))
            if geom:
                features.append({"type": "Feature", "geometry": geom,
                                 "properties": {"id": f, "colour": colour, "case": f == self.h}})
        return {"type": "FeatureCollection", "features": features}


# --- drawing -----------------------------------------------------------------


def _srs(epsg: int) -> osr.SpatialReference:
    s = osr.SpatialReference()
    s.ImportFromEPSG(epsg)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


SRC, WGS = _srs(config.CRS_EPSG), _srs(4326)
TO_WGS = osr.CoordinateTransformation(SRC, WGS)


def composite(win: overlap.Window, classes: dict[str, np.ndarray], png: Path, order=DRAW_ORDER) -> dict:
    """Class memberships as one RGBA PNG in web mercator, each class in its
    .lyrx ramp; returns WGS84 bounds."""
    names = [c for c in order if c in classes and (classes[c] > 0).any()]
    mem = gdal.GetDriverByName("MEM").Create("", win.width, win.height, max(len(names), 1), gdal.GDT_Float32)
    mem.SetGeoTransform(win.geotransform)
    mem.SetProjection(SRC.ExportToWkt())
    for i, c in enumerate(names, 1):
        b = mem.GetRasterBand(i)
        b.SetNoDataValue(0.0)
        b.WriteArray(classes[c].astype(np.float32))
    warped = gdal.Warp("", mem, format="MEM", dstSRS="EPSG:3857", resampleAlg="bilinear")
    longest = max(warped.RasterXSize, warped.RasterYSize)
    if longest > MAX_PNG:
        s = MAX_PNG / longest
        warped = gdal.Translate("", warped, format="MEM", resampleAlg="bilinear",
                                width=max(1, int(warped.RasterXSize * s)),
                                height=max(1, int(warped.RasterYSize * s)))
    out = np.zeros((warped.RasterYSize, warped.RasterXSize, 4), dtype=np.float64)
    for i, c in enumerate(names, 1):
        v = warped.GetRasterBand(i).ReadAsArray().astype(np.float64)
        inside = np.isfinite(v) & (v > 0.0)
        rgba = render._colorize(np.clip(v, 0.0, 1.0), inside, c).astype(np.float64)
        a = rgba[..., 3:4] / 255.0
        out[..., :3] = rgba[..., :3] * a + out[..., :3] * (1.0 - a)
        out[..., 3:4] = a + out[..., 3:4] * (1.0 - a)
    rgb = np.where(out[..., 3:4] > 0, out[..., :3] / np.maximum(out[..., 3:4], 1e-9), 0.0)
    rgba = np.concatenate([rgb, out[..., 3:4] * 255.0], axis=2)
    png.parent.mkdir(parents=True, exist_ok=True)
    render._write_rgba(png, np.clip(np.rint(rgba), 0, 255).astype(np.uint8))
    return render._bounds_wgs84(warped)


def outline(win: overlap.Window, mask: np.ndarray) -> Optional[dict]:
    """A mask's outline as WGS84 GeoJSON geometry, simplified to half a cell."""
    mem = gdal.GetDriverByName("MEM").Create("", win.width, win.height, 1, gdal.GDT_Byte)
    mem.SetGeoTransform(win.geotransform)
    mem.SetProjection(SRC.ExportToWkt())
    mem.GetRasterBand(1).WriteArray(mask.astype(np.uint8))
    vds = ogr.GetDriverByName("MEM").CreateDataSource("")
    layer = vds.CreateLayer("o", SRC, ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
    gdal.Polygonize(mem.GetRasterBand(1), mem.GetRasterBand(1), layer, 0)
    multi = ogr.Geometry(ogr.wkbMultiPolygon)
    for f in layer:
        multi.AddGeometry(f.GetGeometryRef())
    if multi.GetGeometryCount() == 0:
        return None
    geom = multi.SimplifyPreserveTopology(P / 2.0)
    geom.Transform(TO_WGS)
    return json.loads(geom.ExportToJson())


def visible_from(colour: str) -> float:
    """The membership below which the class's .lyrx ramp draws nothing."""
    bounds, colours = render._style(colour)
    below = 0.0
    for bound, rgba in zip(bounds, colours):
        if rgba[3] > 0:
            return below
        below = float(bound)
    return below


def bbox_wgs(win: overlap.Window) -> list[float]:
    x0, y0, x1, y1 = win.bounds
    pts = [TO_WGS.TransformPoint(x, y)[:2] for x, y in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
    return [min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)]


def case_dir(meeting: str, h: int) -> Path:
    return OUT / meeting / "png" / f"{h:04d}"

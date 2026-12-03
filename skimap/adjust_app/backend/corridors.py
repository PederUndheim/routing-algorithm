"""The corridors on the map: the final one as it is now, and each tour's band at
any model and width.

A final corridor is a copy of one tour's band (two or three for a merged
corridor), at the model and width the review picked - see
skimap/corridors_final/build.py and id_map.csv.

## Widths

A width is the band's slack, as a share of the route's own cost (standard
20 %), with its cap `max_gap` scaled in proportion, as config.CORRIDOR_WIDTHS
and REVIEW_CORRIDOR_WIDTHS already are (very narrow 5 %, narrow 10 %, wide
30 %). STEPS is the line the page offers:

- on disk: 5, 10, 20 and 30 %, written for every review model
- cut: any other step narrower than standard, cut from the standard band
  exactly as skimap.corridor_bands does - each cell's extra cost comes back
  out of the standard band, and the band keeps the cells within the smaller
  budget. Checked 2026-11-23 against the narrow bands routing wrote: forest_1_2
  84 of 29.8 million cells differ, forest_1_2_walk none.
- routing: wider than standard and not on disk. Made for the legs of round 2
  by adjust_app.route_wide (25, 35, 40, 50 % into data/adjust/ruting/wide);
  for any other tour it can be chosen, not shown.

Pictures are rendered with the corridor review's renderer and cached: bands on
disk in the review's own cache (data/review/cache), cut bands and the final
corridors in data/adjust/cache. Each is re-rendered when its source is newer.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import numpy as np
from osgeo import gdal

from skimap import config, corridor_bands, paths
from skimap.corridor_review import models as models_module, render, sources

gdal.UseExceptions()

FINAL = paths.DATA / "corridors_final"
CACHE = paths.DATA / "adjust" / "cache"
COLOUR = "blue"
STANDARD = sources.STANDARD

STEPS = (2.5, 5.0, 7.5, 10.0, 12.5, 15.0, 17.5, 20.0, 25.0, 30.0, 35.0, 40.0, 50.0)

WIDE_ROOT = paths.DATA / "adjust" / "ruting" / "wide"
WIDE_PCTS = (25.0, 35.0, 40.0, 50.0)


def _tif_fids(folder: Path) -> dict[int, Path]:
    out = {}
    for tif in folder.glob("*.tif") if folder.is_dir() else ():
        head = tif.name.split("_", 1)[0]
        if head.isdigit():
            out[int(head)] = tif
    return out


def _pct(slack: float) -> float:
    return round(float(slack) * 100, 2)


STD = corridor_bands.band_params(None)
ON_DISK = {_pct(corridor_bands.band_params(w)["slack"]): w
           for w in (STANDARD, *config.CORRIDOR_WIDTHS, *config.REVIEW_CORRIDOR_WIDTHS)}
NAME_PCT = {w: p for p, w in ON_DISK.items()}
STD_PCT = _pct(STD["slack"])


def source_of(pct: float) -> str:
    if pct in ON_DISK:
        return "disk"
    return "cut" if pct < STD_PCT else "routing"


def label(pct: float) -> str:
    return f"{pct:g} %".replace(".", ",")


def _key(pct: float) -> str:
    return f"{pct:g}".replace(".", "_")


class Bands:
    """Every model's tour bands, read once; narrower ones cut on request."""

    def __init__(self) -> None:
        self.config = models_module.load()
        self.paths: dict[str, dict[str, dict[int, Path]]] = {
            m.name: {w: sources.corridor_paths(m, w) for w in sources.widths()}
            for m in self.config.models
        }
        self.labels = {m.name: m.label for m in self.config.models}
        # Wide bands routed for round 2, per model and width; legs.Fresh drops
        # the ones whose route is stale.
        self.wide_routes = {m.name: WIDE_ROOT / m.routes.parent.name / "routes.gpkg" for m in self.config.models}
        self.wide: dict[str, dict[float, dict[int, Path]]] = {
            m.name: {p: _tif_fids(WIDE_ROOT / m.routes.parent.name / f"corridors_w{p:g}") for p in WIDE_PCTS}
            for m in self.config.models
        }
        self.lock = threading.Lock()
        self._costs: dict[str, tuple[dict[int, float], dict[int, str]]] = {}

    def steps(self) -> list[dict[str, Any]]:
        return [{"pct": p, "label": label(p), "source": source_of(p),
                 "name": ON_DISK.get(p)} for p in STEPS]

    def options(self, fid: int) -> list[str]:
        """The models that have this tour's standard band (so every cut width too)."""
        return [m.name for m in self.config.models if fid in self.paths[m.name][STANDARD]]

    # --- one tour's band -----------------------------------------------------------

    def band(self, model: str, pct: float, fid: int) -> tuple[Path, dict]:
        if model not in self.paths:
            raise KeyError(f"ukjent modell {model}")
        source = source_of(pct)
        if source == "routing":
            return self._wide(model, pct, fid)
        if source == "disk":
            width = ON_DISK[pct]
            tif = self.paths[model][width].get(fid)
            if tif is None:
                raise KeyError(f"{model} har ingen {width}-korridor for tur {fid}")
            key = model if width == STANDARD else f"{model}/{width}"
            with self.lock:
                return render.cached_png(key, fid, tif, COLOUR)
        return self._cut(model, pct, fid)

    def tif(self, model: str, pct: float, fid: int) -> Path:
        """The band's GeoTIFF at that width: on disk, cut (made now if need
        be) or routed wide - what a merge reads."""
        source = source_of(pct)
        if source == "disk":
            tif = self.paths[model][ON_DISK[pct]].get(fid)
        elif source == "cut":
            self._cut(model, pct, fid)
            tif = CACHE / "cut" / model / _key(pct) / f"{fid}.tif"
        else:
            tif = self.wide.get(model, {}).get(pct, {}).get(fid)
        if tif is None or not tif.is_file():
            raise LookupError(f"{model} har ingen {label(pct)}-korridor for tur {fid}")
        return tif

    def _wide(self, model: str, pct: float, fid: int) -> tuple[Path, dict]:
        tif = self.wide.get(model, {}).get(pct, {}).get(fid)
        if tif is None:
            raise LookupError(f"{label(pct)} finnes ikke ennå for tur {fid} - lages i neste ruting")
        png = CACHE / "wide" / model / _key(pct) / f"{fid}.png"
        meta = png.with_suffix(".json")
        with self.lock:
            if png.is_file() and meta.is_file() and not render._stale(png, tif):
                return png, json.loads(meta.read_text(encoding="utf-8"))
            png.parent.mkdir(parents=True, exist_ok=True)
            bounds = render.to_png(tif, png, colour=COLOUR)
            meta.write_text(json.dumps(bounds), encoding="utf-8")
            return png, bounds

    def _cut(self, model: str, pct: float, fid: int) -> tuple[Path, dict]:
        standard = self.paths[model][STANDARD].get(fid)
        if standard is None:
            raise KeyError(f"{model} har ingen korridor for tur {fid}")
        folder = CACHE / "cut" / model / _key(pct)
        png, meta = folder / f"{fid}.png", folder / f"{fid}.json"
        with self.lock:
            if png.is_file() and meta.is_file() and not render._stale(png, standard):
                return png, json.loads(meta.read_text(encoding="utf-8"))
            costs, engines = self._model_costs(model)
            if fid not in costs:
                raise KeyError(f"{model} har ingen rute for tur {fid}")
            out, like = cut(standard, costs[fid], engines.get(fid, "cost"), pct / 100)
            folder.mkdir(parents=True, exist_ok=True)
            tif = folder / f"{fid}.tif"
            corridor_bands._write(out, like, tif)
            like = None
            bounds = render.to_png(tif, png, colour=COLOUR)
            meta.write_text(json.dumps(bounds), encoding="utf-8")
            return png, bounds

    def _model_costs(self, model: str) -> tuple[dict[int, float], dict[int, str]]:
        if model not in self._costs:
            folder = self.config.model(model).routes.parent
            self._costs[model] = (corridor_bands._costs(folder), corridor_bands._engines(folder))
        return self._costs[model]

    # --- the final set -------------------------------------------------------------

    def final(self, cid: int) -> tuple[Path, dict]:
        tif = FINAL / "corridors" / f"{cid:04d}.tif"
        if not tif.is_file():
            raise KeyError(f"ingen korridor {cid}")
        png = CACHE / "final" / f"{cid:04d}.png"
        meta = png.with_suffix(".json")
        with self.lock:
            if png.is_file() and meta.is_file() and not render._stale(png, tif):
                return png, json.loads(meta.read_text(encoding="utf-8"))
            png.parent.mkdir(parents=True, exist_ok=True)
            bounds = render.to_png(tif, png, colour=COLOUR)
            meta.write_text(json.dumps(bounds), encoding="utf-8")
            return png, bounds


def cut(standard: Path, cost_opt: float, engine: str, slack: float) -> tuple[np.ndarray, gdal.Dataset]:
    """corridor_bands.cut for any slack below standard's, max_gap in proportion."""
    source = gdal.Open(str(standard))
    w = source.GetRasterBand(1).ReadAsArray().astype(np.float64)
    nodata = source.GetRasterBand(1).GetNoDataValue()
    inside = np.isfinite(w) & (w >= 0) & (w != nodata)
    dst = {**STD, "slack": slack, "max_gap": float(STD["max_gap"]) * slack / float(STD["slack"])}
    g_std = corridor_bands.budget(cost_opt, STD, engine)
    g_dst = corridor_bands.budget(cost_opt, dst, engine)
    if g_dst > g_std:
        raise ValueError("bredere enn standard kan ikke skjæres ut")
    gap = np.full(w.shape, np.inf)
    gap[inside] = g_std * (1.0 - np.power(w[inside], 1.0 / float(STD["gamma"])))
    keep = gap <= g_dst
    out = np.full(w.shape, float(config.NODATA), dtype=np.float32)
    out[keep] = np.power(1.0 - gap[keep] / g_dst, float(dst["gamma"]))
    return out, source

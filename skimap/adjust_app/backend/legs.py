"""Round 2: what each corridor becomes, tour by tour ("legs").

Round 1 recorded per corridor a width, a model, a class, and the tour edits
made in ArcGIS with the tour ids they gave. Round 2 turns that into a plan
the final corridor set can be rebuilt from, and finds what still needs work.

A corridor becomes one of:

    keep     nothing recorded, or only Ingen endring - the final tif stands
    update   the same tours at a new width or model (or only a new class)
    reroute  tours edited in ArcGIS (new midpoint, moved end, ...): the
             corridor is built again from its legs, each routed again
    split    two corridors: tour 1 keeps the corridor's id, tour 2 gets a
             new id after the highest one (user, 2026-11-24)
    remove   deleted - its id becomes a gap, never reused

Its legs are the tours named in its fixes (midpoint: all of them, e.g. the old
tour up to the new midpoint and the new one on to the summit), or its tours
now when the fix named none (a moved end keeps the tour id).

Each leg gets a model and a width: its own when set in round 2, else the
corridor's from round 1, else - for a tour that did not change - the one it
has now. A re-routed tour has no "now", so it needs a model chosen.

A model only counts for a leg when its route is fresh: routed from the tour
as it is in tours.gpkg now (the same straight-line length to 0.5 m as
routing.prune_stale checks, and a standard band on disk). The models nobody
re-routed still hold the old route of a moved tour; those are never offered.

Pure reading: nothing here writes.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from osgeo import ogr

from skimap import paths, routing, tours as tours_module

from . import corridors as corridors_module

ogr.UseExceptions()

# The models routed again for round 2 (user, 2026-11-24): forest_1_2,
# forest_1_2 with r.walk, and 3.0/3.0 (the review's `baseline`) - the only
# ones a new or moved tour can be fresh in (adjust_app/scripts/route.sh).
# no_tracks added the same day on request. forest_1_2_road (+ _walk) added
# 2026-12-01: roads/trails keep their reduction on steep and exposed ground;
# routed only for the corridors asked for (adjust_app.route_models).
ROUND2_MODELS = ("forest_1_2", "forest_1_2_walk", "baseline", "no_tracks",
                 "forest_1_2_road", "forest_1_2_road_walk",
                 # 2026-12-03: lab models, trails reduce outside forest too
                 # (adjust_app.route_lab, corridors 315 and 957 first).
                 "forest_1_2_road_trail", "forest_1_2_road_trail_walk")

FIX_TOURS = ("midpointTours", "endpointTours", "trimTours", "otherTours")
REROUTE = ("midpoint", "endpoint", "trim", "other")


def tour_ids(text: str) -> list[int]:
    return [int(t) for t in re.findall(r"\d+", text or "")]


# tours.gpkg as the final set was built from it (git 0a99697, 2026-11-02: the
# 10-29 build, the 11-02 removals and tour 1423). A tour whose start or end is
# more than MOVED_M from this was edited in ArcGIS after the final build.
BASIS = paths.DATA / "adjust" / "ruting" / "tours_at_final_build.gpkg"
MOVED_M = 1.0


@dataclass
class Fresh:
    """Which models hold a route made from each tour as it is now, and which
    tours were edited since the final build."""
    tours: dict[int, tours_module.Tour]
    by_model: dict[str, set[int]] = field(default_factory=dict)
    moved: set[int] = field(default_factory=set)
    bands: Any = None

    @classmethod
    def read(cls, bands: corridors_module.Bands) -> "Fresh":
        tours = {t.fid: t for t in tours_module.read_tours(paths.TOURS)}
        out = cls(tours, bands=bands)
        basis = {t.fid: t for t in tours_module.read_tours(BASIS)}
        far = lambda a, b: ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 > MOVED_M  # noqa: E731
        out.moved = {fid for fid, t in tours.items() if fid in basis
                     and (far(t.start, basis[fid].start) or far(t.end, basis[fid].end))}
        for model in bands.config.models:
            standard = bands.paths[model.name][corridors_module.STANDARD]
            out.by_model[model.name] = {fid for fid, straight in _straight(model.routes).items()
                                        if fid in tours and fid in standard
                                        and abs(straight - tours[fid].straight_km * 1000.0) <= 0.5}
            # The wide bands too: drop any whose route is stale.
            fresh_wide = {fid for fid, straight in _straight(bands.wide_routes[model.name]).items()
                          if fid in tours and abs(straight - tours[fid].straight_km * 1000.0) <= 0.5}
            for pct in bands.wide[model.name]:
                bands.wide[model.name][pct] = {f: p for f, p in bands.wide[model.name][pct].items()
                                               if f in fresh_wide}
        return out

    def models(self, fid: int) -> list[str]:
        return [m for m, fids in self.by_model.items() if fid in fids]

    def wide(self, model: str, pct: float) -> set[int]:
        return set(self.bands.wide.get(model, {}).get(pct, {}))


def _straight(routes: Path) -> dict[int, float]:
    if not routes.is_file():
        return {}
    ds = ogr.Open(str(routes))
    layer = ds.GetLayerByName(routing.ROUTES_LAYER) or ds.GetLayer(0)
    out = {int(f.GetField("tour_fid")): float(f.GetField("straight_m") or 0.0)
           for f in layer if f.GetField("tour_fid") is not None}
    ds = None
    return out


def final_fids() -> set[int]:
    """Every tour in the final set now (id_map.csv)."""
    with open(paths.DATA / "corridors_final" / "id_map.csv", encoding="utf-8-sig") as handle:
        return {int(r["tour_fid"]) for r in csv.DictReader(handle) if r.get("corridor_id")}


def plan(cid: int, row: Optional[dict[str, Any]], corridor, fresh: Fresh, in_final: set[int]) -> dict[str, Any]:
    """What corridor `cid` becomes - see the module doc. Groups are the
    corridors it becomes (two for a split); each leg says what it is and which
    models have a fresh route for it."""
    row = row or {}
    now = {p.fid: p for p in corridor.parts}
    warnings: list[str] = []

    def leg(fid: int) -> dict[str, Any]:
        part = now.get(fid)
        models = fresh.models(fid)
        if fid not in fresh.tours:
            status = "mangler"
            warnings.append(f"Tur {fid} finnes ikke i tours.gpkg")
        elif fid in fresh.moved:
            status = "flyttet"
        elif fid in in_final:
            status = "uendret"
        else:
            status = "ny"
        wide = {m: [p for p in corridors_module.WIDE_PCTS if fid in fresh.wide(m, p)] for m in models}
        return {"fid": fid, "status": status, "models": models, "wide": {m: w for m, w in wide.items() if w},
                "now": {"model": part.model, "width": corridors_module.NAME_PCT.get(part.width)}
                if part is not None and status == "uendret" else None}

    if row.get("remove"):
        action, groups = "remove", []
    elif row.get("split"):
        action = "split"
        groups = []
        for n in (1, 2):
            fids = tour_ids(row.get(f"split{n}Tours", ""))
            if not fids:
                warnings.append(f"Tur {n} i delingen har ingen tur-ID")
            groups.append({"n": n, "id": cid if n == 1 else None, "legs": [leg(f) for f in fids]})
    elif any(row.get(e) for e in REROUTE):
        action = "reroute"
        fids = list(dict.fromkeys(f for key in FIX_TOURS for f in tour_ids(row.get(key, ""))))
        groups = [{"n": 1, "id": cid, "legs": [leg(f) for f in (fids or list(now))]}]
    else:
        changed = row.get("width") is not None or row.get("model") or row.get("kast") or row.get("legs")
        action = "update" if changed else "keep"
        groups = [{"n": 1, "id": cid, "legs": [leg(f) for f in now]}]

    legs = [l for g in groups for l in g["legs"]]
    moved_here = [f for f in now if f in fresh.moved]
    if action in ("keep", "update") and moved_here:
        warnings.append("Tur " + ", ".join(map(str, moved_here)) + " er endret i ArcGIS, men korridoren har ingen fiks registrert")
    if action in ("reroute", "split"):
        gone = [f for f in now if f not in {l["fid"] for l in legs}]
        if gone:
            warnings.append("Tur " + ", ".join(map(str, gone)) + " er ikke med lenger")
    unrouted = [l["fid"] for l in legs if l["status"] != "mangler" and not l["models"]]
    # Edited in ArcGIS after "Leggene er ferdige": the legs need looking at again.
    seen = row.get("legsSeen") or {}
    changed = [l["fid"] for l in legs if row.get("legsDone") and l["fid"] in fresh.tours
               and not same_place(fresh.tours[l["fid"]], seen.get(str(l["fid"])))]
    return {"action": action, "groups": groups, "warnings": warnings, "unrouted": unrouted, "changed": changed}


def place(tour: tours_module.Tour) -> list[float]:
    """A tour's start and end, as stored in legsSeen."""
    return [round(v, 2) for v in (*tour.start, *tour.end)]


def same_place(tour: tours_module.Tour, seen: Optional[list[float]]) -> bool:
    if not seen or len(seen) != 4:
        return False
    now = place(tour)
    return all(abs(a - b) <= MOVED_M for a, b in zip(now, seen))


def choice(row: Optional[dict[str, Any]], l: dict[str, Any]) -> dict[str, Any]:
    """A leg's model and width as it would be built (frontend/src/choice.ts has
    the same rule): its own, else the corridor's, else what it has now."""
    row = row or {}
    own = dict((row.get("legs") or {}).get(str(l["fid"])) or {})
    if own.get("model") not in l["models"]:     # never a model with a stale route
        own["model"] = None
    model = own.get("model") or (row.get("model") if row.get("model") in l["models"] else None) \
        or (l["now"] or {}).get("model")
    width = own.get("width")
    if width is None:
        width = row.get("width")
    if width is None:
        width = (l["now"] or {}).get("width") or corridors_module.STD_PCT
    return {"model": model, "width": width,
            "modelFrom": "legg" if own.get("model") else "korridor" if model and model == row.get("model") else "nå" if model else None,
            "widthFrom": "legg" if own.get("width") is not None else "korridor" if row.get("width") is not None else "nå"}


def attention(p: dict[str, Any], row: Optional[dict[str, Any]]) -> Optional[str]:
    """Why the corridor needs looking at in round 2, or None:

        ruting   a leg has no fresh route in any model yet
        velg     a leg has no model (a re-routed tour has none until chosen)
        sjekk    re-routed or split, everything chosen, not marked done
        advarsel something does not add up (see warnings)
    """
    row = row or {}
    if p["unrouted"]:
        return "ruting"
    if p["warnings"]:
        return "advarsel"
    if any(choice(row, l)["model"] is None for g in p["groups"] for l in g["legs"]):
        return "velg"
    if p["action"] in ("reroute", "split"):
        if not row.get("legsDone") or p.get("changed"):
            return "sjekk"
    return None

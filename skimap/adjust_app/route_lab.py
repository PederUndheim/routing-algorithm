r"""Route the tours of the corridors you name in a LAB model (data/test/lab/,
e.g. more_tracks_10_walk) - for legs whose corridor was built with one
(2026-12-02: the user wants a corridor's own model offered for its new legs).

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m adjust_app.route_lab more_tracks_10_walk --corridor 36
    ... --fid 1570                     tours by id as well (or only)

A lab surface covers only the tiles its profile's tours reach, so first the
tiles the new tours reach are built into it (with the owner's profile - for a
`surface_from` model the surface's own) and the VRT is mosaicked again; tiles
already there are kept. Then the model's routes of tours deleted or moved in
tours.gpkg are dropped (routing.prune_stale against the whole tour file) and
the tours routed, as `lab route` does, into the model's own folder; then the
5 % bands are cut. The profile files are not touched. No 25-50 % bands: the
lab surface stops a little outside the tours' windows, where a wide band would
be cut off. Then Les inn turer og ruter in Justering.
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import Optional

from adjust_app.route_models import _step, _wait_for_lock, corridor_tours


def _fids_arg(fids: list[int]) -> list[str]:
    return ["--fid", *map(str, fids)]


def _profile(name: str):
    """The profile, with SKIMAP_PROFILE set before config is imported."""
    from skimap import lab
    path = lab.resolve(name)
    os.environ["SKIMAP_PROFILE"] = str(path)
    profile = lab.load(path)
    lab._live(profile)
    return profile


def _tours(fids: list[int]) -> list:
    from skimap import tours as tours_module
    return [t for t in tours_module.read_tours() if t.fid in set(fids)]


def surface(name: str, fids: list[int]) -> int:
    """Build the tiles these tours reach that the surface lacks; mosaic again."""
    from skimap import lab, mosaic
    from skimap.cost_surface.surface import build_all
    profile = _profile(name)
    tiles, _ = lab.tiles_for(_tours(fids))
    missing = [t for t in tiles if not (profile.tiles_dir / t / "cost_surface.tif").exists()]
    print(f"{name}: turene når {len(tiles)} fliser, {len(missing)} mangler i flaten")
    if not missing:
        return 0
    failed = build_all(only=missing, jobs=8, tiles_root=profile.tiles_dir)
    if failed:
        print(f"feilet: {failed}")
        return 1
    mosaic.build_mosaic(out_path=profile.vrt, tiles_root=profile.tiles_dir)
    return 0


def route(name: str, fids: list[int]) -> int:
    """As lab.route, for these tours only, after dropping stale routes."""
    from skimap import config, routing, tours as tours_module
    profile = _profile(name)
    every = tours_module.read_tours()
    routing.prune_stale(every, profile.routes, profile.corridors)
    walk = config.ROUTING.get("engine") == "walk"
    results = routing.run_batch(
        [t for t in every if t.fid in set(fids)], out_dir=profile.root, merge=False, prune=False,
        surface=profile.vrt, cost_raster=profile.cost_raster,
        gap_dir=profile.root / "gaps" if walk else None,
        mapset=f"lab_{routing.slug(profile.name)}",
    )
    failed = [r.tour.fid for r in results if not r.ok]
    if failed:
        print(f"feilet: {failed}")
    return 1 if failed else 0


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="adjust_app.route_lab")
    parser.add_argument("model", help="a lab profile, e.g. more_tracks_10_walk")
    parser.add_argument("--corridor", nargs="+", type=int, default=[], help="corridor ids")
    parser.add_argument("--fid", nargs="+", type=int, default=[], help="tour ids")
    parser.add_argument("--stage", choices=("surface", "route"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.stage == "surface":     # each stage in its own process: config is
        return surface(args.model, args.fid)   # read once, at import
    if args.stage == "route":
        return route(args.model, args.fid)

    from skimap import lab
    from skimap import tours as tours_module
    owner = lab.load(lab.resolve(args.model)).surface_from or args.model
    by_corridor = corridor_tours(set(args.corridor))
    for cid, fids in sorted(by_corridor.items()):
        print(f"korridor {cid}: turer {' '.join(map(str, sorted(fids))) or 'INGEN - finnes ikke?'}")
    exists = {t.fid for t in tours_module.read_tours()}
    fids = sorted(set(args.fid).union(*by_corridor.values()) & exists)
    if not fids:
        print("ingen turer å rute")
        return 1
    print(f"{len(fids)} turer i {args.model}" + (f" (flaten er {owner}s)" if owner != args.model else ""))
    lock = _wait_for_lock()  # noqa: F841 - one routing at a time, as route_models
    me = ["adjust_app.route_lab"]
    # Each stage's process gets its profile in the environment from the start:
    # config reads SKIMAP_PROFILE once, at its first import (lab._live checks).
    os.environ["SKIMAP_PROFILE"] = str(lab.resolve(owner))
    rc = _step(f"lab_surface_{owner}", [*me, owner, "--stage", "surface", *_fids_arg(fids)])
    if rc:
        return rc
    os.environ["SKIMAP_PROFILE"] = str(lab.resolve(args.model))
    rc = _step(f"lab_route_{args.model}", [*me, args.model, "--stage", "route", *_fids_arg(fids)])
    if rc:
        return rc
    os.environ.pop("SKIMAP_PROFILE")
    if rc:
        return rc
    return _step(f"lab_bands_{args.model}", ["skimap.corridor_bands", "derive",
                                             f"data/test/lab/{args.model}", "--width", "very_narrow"])


if __name__ == "__main__":
    sys.exit(main())

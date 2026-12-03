"""Appendix figure: every cost function that builds the cost surface.

Draws the curves straight from the model code - skimap.cost_surface.transforms,
skimap.cost_surface.combine, skimap.data_preprocessing.derived.pra_runout and
skimap.data_preprocessing.tracks.normalize - evaluated on 1D numpy arrays, so
the figure cannot drift from what the cost surface actually does. Nothing is
re-implemented here except the two-line ceiling * weight step for the GPS
tracks, which lives inline in cost_surface.surface (step 5), not in a function.

The model parameters come from skimap.config (and from a SKIMAP_PROFILE, if
one is set, exactly as for a cost surface build). To try other values without
touching config.py, put them in PARAM_OVERRIDES below.

Run with the QGIS Python (the package imports osgeo):

    & "C:\\Program Files\\QGIS 4.2.0\\bin\\python-qgis.bat" plot_cost_functions.py
    ... plot_cost_functions.py --panels-only
    ... plot_cost_functions.py --combined-only --out-dir some/where

Outputs (relative to this file unless --out-dir is given):
    figures/cost_functions.pdf / .svg / .png (300 dpi)
    figures/cost_function_panels/panel_a_slope.svg ... panel_f_tracks.svg
    figures/cost_functions_clean.svg, figures/cost_function_panels_clean/*.svg
        - curves, guide lines, axis lines and tick numbers only (MAKE_CLEAN, --no-clean)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The package sits at HERE/skimap. Put HERE first so `import skimap` finds it
# even when run from the repo root, where skimap/ would otherwise import as
# an empty namespace package.
sys.path.insert(0, str(HERE))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from skimap import config  # noqa: E402

# =============================================================================
# PARAMETERS
# =============================================================================
#
# Model parameters are read from skimap.config at plot time. To try other
# values, override them here - same names and nesting as config.py, merged
# dict by dict, unknown keys are an error. For example:
#
#   PARAM_OVERRIDES = {
#       "SLOPE": {"jump_start": 28.0},
#       "WINDSHELTER": {"k": 4.0},
#       "TRACKS": {"max_reduction_forest": 3.0},
#   }
#
# Note SLOPE["max_cost"] is set from BASE_MAX_COST once, at import of
# config.py; changing BASE_MAX_COST here does not re-derive it.
PARAM_OVERRIDES: dict = {}

# --- what to write ---
MAKE_COMBINED = True        # the 2 x 3 figure (pdf, svg, png)
MAKE_PANELS = True          # one transparent SVG per panel
# Also write a "clean" SVG of each of the above: only the curves, the dashed
# guide lines (if CLEAN_GUIDES), the axis lines and the tick numbers - no
# titles, axis labels, panel letters, annotations, shading or legend. Same
# page and axes box as the labelled version, so the two can be stacked on top
# of each other.
MAKE_CLEAN = True
CLEAN_GUIDES = True         # keep the dashed/dotted guide lines in the clean SVGs
OUT_DIR = HERE / "figures"
COMBINED_NAME = "cost_functions"
PANEL_DIR_NAME = "cost_function_panels"
CLEAN_SUFFIX = "_clean"     # cost_functions_clean.svg, cost_function_panels_clean/
PNG_DPI = 300

# --- x ranges (the input variable of each panel) ---
SLOPE_RANGE = (0.0, 60.0)          # deg, panel (a)
STEEP_RANGE = (40.0, 60.0)         # deg, panel (b)
PRA_RANGE = (0.0, 1.0)             # release probability as a fraction, panel (c)
RUNOUT_RANGE = (0.0, 500.0)        # m from the release area, panel (d)
WINDSHELTER_RANGE = (-1.0, 1.0)    # index, panel (e)
PERCENTILE_RANGE = (0.0, 100.0)    # track-density percentile within a tile, panel (f)
N_SAMPLES = 4001                   # points per curve

# --- size and type ---
FIG_WIDTH_CM = 17.0                # full page width
FIG_HEIGHT_CM = 11.0
PANEL_WIDTH_CM = FIG_WIDTH_CM / 3  # separate panels: same footprint as in the grid
PANEL_HEIGHT_CM = FIG_HEIGHT_CM / 2
FONT_FAMILY = ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"]
FONT_SIZE = 8.0                    # ticks, axis labels, annotations (journal minimum)
TITLE_SIZE = 8.0
LABEL_SIZE = 9.5                   # the bold (a)-(f)
LINE_WIDTH = 1.4
# "path" turns text into outlines in the SVGs, so they render identically in
# Canva or anywhere else without the font installed. "none" keeps it as
# editable text. The PDF always embeds the font as TrueType.
SVG_FONTTYPE = "path"

# --- colours ---
COLOR = "#2a78d6"                  # every curve
COLOR_2 = "#eb6834"                # second line where two are compared (panel f)
GUIDE = "#6b6b6b"                  # dashed reference lines and annotations
SHADE = "#d9d9d9"                  # the exposed-ridge band in panel (e)
INK = "#1f1f1f"                    # text and spines

# =============================================================================


def apply_overrides(overrides: dict) -> None:
    """Merge PARAM_OVERRIDES into skimap.config, like a lab profile does."""
    for key, value in overrides.items():
        if not hasattr(config, key) or key.startswith("_"):
            raise KeyError(f"PARAM_OVERRIDES: {key!r} is not a parameter in skimap.config")
        current = getattr(config, key)
        if isinstance(current, dict):
            unknown = set(value) - set(current)
            if unknown:
                raise KeyError(f"PARAM_OVERRIDES: {key} has no key(s) {sorted(unknown)}")
            setattr(config, key, {**current, **value})
        else:
            setattr(config, key, value)


# --- the model, evaluated on 1D arrays ----------------------------------------
# Each returns (x, y) for one panel. The imports are the production functions.


def slope_curve():
    from skimap.cost_surface import transforms

    s = np.linspace(*SLOPE_RANGE, N_SAMPLES)
    return s, transforms.slope_cost(s)


def steep_curve():
    from skimap.cost_surface import combine

    s = np.linspace(*STEEP_RANGE, N_SAMPLES)
    return s, combine.steep_slope_barrier(s, **config.STEEP_SLOPE_BARRIER)


def pra_curve():
    """The release term alone: runout set to 'beyond reach' everywhere.

    The code reads PRA in percent (1-99, config.PRA_RUNOUT); the axis is the
    same value as a fraction.
    """
    from skimap.data_preprocessing.derived import pra_runout

    frac = np.linspace(*PRA_RANGE, N_SAMPLES)
    beyond = np.full_like(frac, config.PRA_RUNOUT["runout_max_distance"])
    return frac, pra_runout({"pra": frac * 100.0, "runout": beyond})


def runout_curve():
    """The runout term alone: PRA set to the raster's 'no release area' value.

    Distance 0 is release ground itself and takes no runout cost, so the
    curve starts one sample in.
    """
    from skimap.data_preprocessing.derived import pra_runout

    d = np.linspace(*RUNOUT_RANGE, N_SAMPLES)[1:]
    no_release = np.full_like(d, -128.0)
    return d, pra_runout({"pra": no_release, "runout": d})


def windshelter_curves():
    from skimap.cost_surface import transforms

    w = np.linspace(*WINDSHELTER_RANGE, N_SAMPLES)
    return w, transforms.windshelter_cost(w), transforms.ridge_cost(w)


def track_curves():
    """Cost reduction against a cell's density percentile within its tile.

    normalize() ranks each tile's tracked cells against each other
    (curve "tile_bands"). Feeding it a reference population spread evenly
    from min_density upwards makes density min_density + p sit at exactly
    the p-th percentile, so the x axis reads as percentile directly. The
    ceiling * weight step is cost_surface.surface step 5.
    """
    from skimap.data_preprocessing import tracks

    t = config.TRACKS
    if t.get("curve") != "tile_bands":
        raise ValueError(
            f"Panel (f) plots per-tile percentiles, but TRACKS['curve'] is "
            f"{t.get('curve')!r}; its x axis would be national density instead."
        )
    floor = float(t.get("min_density", 1.0))
    n_ref = max(100_001, int(t.get("min_positive_px", 0)) + 1)
    reference = np.linspace(floor, floor + 100.0, n_ref)
    p = np.linspace(*PERCENTILE_RANGE, N_SAMPLES)
    unit = tracks.normalize(floor + p, (0.0, 1.0), params=t, reference=reference)
    return (p,
            float(t["max_reduction_forest"]) * unit,
            float(t["max_reduction"]) * unit)


# --- drawing ------------------------------------------------------------------

CURVE = "curve"   # gid on the model curves: what strip() keeps
GUIDE_LINE = "guide"   # gid on the dashed guide lines: kept too if CLEAN_GUIDES


def strip(ax) -> None:
    """Reduce a drawn panel to its curves, guide lines (if CLEAN_GUIDES),
    axis lines and tick numbers."""
    keep = {CURVE, GUIDE_LINE} if CLEAN_GUIDES else {CURVE}
    ax.set_title("", loc="left")
    ax.set_xlabel("")
    ax.set_ylabel("")
    for artist in [*ax.texts, *ax.patches, *ax.collections]:
        artist.remove()
    for line in list(ax.lines):
        if line.get_gid() not in keep:
            line.remove()
    if ax.get_legend():
        ax.get_legend().remove()



def unique_ids(fig) -> None:
    """Number the gids just before saving: the SVG writes each as an `id`,
    and several lines sharing one is invalid SVG that Canva refuses to
    import. strip() reads the plain gids, so this runs after it."""
    n = 0
    for ax in fig.axes:
        for line in ax.lines:
            if line.get_gid() in (CURVE, GUIDE_LINE):
                n += 1
                line.set_gid(f"{line.get_gid()}_{n}")


def style() -> None:
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": FONT_FAMILY,
        "font.size": FONT_SIZE,
        "axes.labelsize": FONT_SIZE,
        "axes.titlesize": TITLE_SIZE,
        "xtick.labelsize": FONT_SIZE,
        "ytick.labelsize": FONT_SIZE,
        "legend.fontsize": FONT_SIZE,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": INK,
        "axes.labelcolor": INK,
        "axes.linewidth": 0.6,
        "xtick.color": INK,
        "ytick.color": INK,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 3,
        "ytick.major.size": 3,
        "axes.grid": False,
        "lines.linewidth": LINE_WIDTH,
        "lines.solid_capstyle": "round",
        "pdf.fonttype": 42,
        "svg.fonttype": SVG_FONTTYPE,
        "text.color": INK,
    })


def vline(ax, x, text=None, *, y=0.97, ha="left", dx=3):
    """Dashed guide line, optionally labelled near the top of the axes."""
    ax.axvline(x, color=GUIDE, lw=0.7, ls=(0, (3, 2)), zorder=1, gid=GUIDE_LINE)
    if text:
        ax.annotate(text, xy=(x, y), xycoords=("data", "axes fraction"),
                    xytext=(dx if ha == "left" else -dx, 0), textcoords="offset points",
                    ha=ha, va="top", color=GUIDE, fontsize=FONT_SIZE)


def head(ax, label: str, title: str) -> None:
    """Panel title, left-aligned to the axes, and the bold label at the
    panel's top-left corner, on the same baseline."""
    ax.set_title(title, loc="left", pad=7, color=INK)
    ax.annotate(label, xy=(0, 1), xycoords="axes fraction",
                xytext=(-30, 7), textcoords="offset points",
                ha="left", va="baseline", fontsize=LABEL_SIZE, fontweight="bold")


def weight(name: str) -> str:
    return f"weight {config.WEIGHTS[name]:.2f}"


def draw_a(ax):
    s, c = slope_curve()
    p = config.SLOPE
    ax.plot(s, c, color=COLOR, gid=CURVE)
    vline(ax, p["jump_start"])
    vline(ax, p["jump_end"], f"{p['jump_start']:g}/{p['jump_end']:g}°", y=0.97)
    vline(ax, p["tail_end"], f"{p['tail_end']:g}°", y=0.8)
    ax.set_xlim(*SLOPE_RANGE)
    ax.set_ylim(0, config.BASE_MAX_COST * 1.1)
    ax.set_xticks(np.arange(SLOPE_RANGE[0], SLOPE_RANGE[1] + 1, 15))
    ax.set_xlabel("Slope angle (°)")
    ax.set_ylabel("Cost")
    head(ax, "(a)", f"Slope ({weight('slope')})")


def draw_b(ax):
    s, c = steep_curve()
    b = config.STEEP_SLOPE_BARRIER
    on = c > 0                      # zero below start_deg: no barrier, nothing to log
    ax.plot(s[on], c[on], color=COLOR, gid=CURVE)
    vline(ax, b["start_deg"], f"{b['start_deg']:g}°", ha="right")
    vline(ax, b["full_deg"], f"{b['full_deg']:g}°")
    ax.set_yscale("log")
    ax.set_xlim(*STEEP_RANGE)
    ax.set_ylim(b["start_value"] / 2, b["barrier_value"] * 2)
    ticks = [100, 200, 500, 1000, 1500]
    ax.set_yticks(ticks, [f"{t:g}" for t in ticks])
    ax.yaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.set_xticks(np.arange(STEEP_RANGE[0], STEEP_RANGE[1] + 1, 5))
    ax.text(0.97, 0.05, f"No barrier\nbelow {b['start_deg']:g}°", transform=ax.transAxes,
            ha="right", va="bottom", color=GUIDE, fontsize=FONT_SIZE)
    ax.set_xlabel("Slope angle (°)")
    ax.set_ylabel("Cost")
    head(ax, "(b)", "Very steep terrain (maximum)")


def draw_c(ax):
    x, c = pra_curve()
    thr = config.PRA_RUNOUT["release_threshold"] / 100.0
    ax.plot(x, c, color=COLOR, gid=CURVE)
    vline(ax, thr, f"PRA ≥ {thr:.2f}")
    ax.text(0.97, 0.05, f"Below {thr:.2f}:\nrunout cost, see (d)", transform=ax.transAxes,
            ha="right", va="bottom", color=GUIDE, fontsize=FONT_SIZE)
    ax.set_xlim(*PRA_RANGE)
    ax.set_ylim(0, config.BASE_MAX_COST * 1.1)
    ax.set_xlabel("Potential release area, PRA (–)")
    ax.set_ylabel("Cost")
    head(ax, "(c)", f"Avalanche: PRA ({weight('pra_runout')})")


def draw_d(ax):
    d, c = runout_curve()
    p = config.PRA_RUNOUT
    ax.plot(d, c, color=COLOR, gid=CURVE)
    ax.text(0.97, 0.95,
            "exp[−(λd)$^{α}$]\n"
            f"λ = {p['weibull_lambda']:g} m$^{{-1}}$\n"
            f"α = {p['weibull_alpha']:g}",
            transform=ax.transAxes, ha="right", va="top", color=GUIDE,
            fontsize=FONT_SIZE, linespacing=1.4)
    ax.set_xlim(*RUNOUT_RANGE)
    ax.set_ylim(0, p["runout_out"][1] * 1.1)
    ax.set_xlabel("Distance from release area, d (m)")
    ax.set_ylabel("Cost")
    head(ax, "(d)", f"Avalanche: runout ({weight('pra_runout')})")


def draw_e(ax):
    w, c, ridge = windshelter_curves()
    r = config.RIDGE_COST
    ax.axvspan(WINDSHELTER_RANGE[0], r["threshold"], color=SHADE, lw=0, zorder=0)
    ax.plot(w, c, color=COLOR, gid=CURVE)
    ax.text((WINDSHELTER_RANGE[0] + r["threshold"]) / 2, 0.95,
            f"+{r['extra']:g}\nridge\npenalty", transform=ax.get_xaxis_transform(),
            ha="center", va="top", color=INK, fontsize=FONT_SIZE)
    ax.text(0.97, 0.05, "← exposed   sheltered →", transform=ax.transAxes,
            ha="right", va="bottom", color=GUIDE, fontsize=FONT_SIZE)
    ax.set_xlim(*WINDSHELTER_RANGE)
    ax.set_ylim(0, config.WINDSHELTER["max_cost"] * 1.1)
    ax.set_xlabel("Wind shelter index (–)")
    ax.set_ylabel("Cost")
    head(ax, "(e)", f"Wind shelter ({weight('windshelter')})")


def draw_f(ax):
    p, forest, open_ = track_curves()
    t = config.TRACKS
    top = float(t["max_reduction_forest"])
    ax.axhline(top, color=GUIDE, lw=0.7, ls=(0, (1, 2)), zorder=1, gid=GUIDE_LINE)
    ax.annotate(f"Max. {top:g}", xy=(0, top), xycoords=("axes fraction", "data"),
                xytext=(2, 2), textcoords="offset points",
                ha="left", va="bottom", color=GUIDE, fontsize=FONT_SIZE)
    ax.plot(p, forest, color=COLOR, label="Forest", gid=CURVE)
    ax.plot(p, open_, color=COLOR_2, ls=(0, (4, 1.5)), label="Open", gid=CURVE)
    for pct, _ in t["bands"]:
        vline(ax, pct)
    ax.legend(loc="center left", bbox_to_anchor=(0.0, 0.55), frameon=False,
              handlelength=1.8, handletextpad=0.5, borderaxespad=0.2)
    ax.set_xlim(*PERCENTILE_RANGE)
    ax.set_ylim(0, top * 1.25)
    ax.set_xticks([0, 25, 50, 80, 100])
    ax.set_xlabel("Track density percentile in tile")
    ax.set_ylabel("Cost reduction")
    head(ax, "(f)", "GPS track density")


PANELS = [
    ("a", "slope", draw_a),
    ("b", "very_steep", draw_b),
    ("c", "pra", draw_c),
    ("d", "runout", draw_d),
    ("e", "windshelter_ridges", draw_e),
    ("f", "tracks", draw_f),
]

CM = 1 / 2.54


def make_combined(out_dir: Path, *, clean: bool = False) -> list[Path]:
    """The 2 x 3 figure. `clean` writes the stripped SVG instead.

    The clean one is laid out WITH its labels and only then stripped, with the
    layout frozen in between, so its axes land exactly where the labelled
    figure's do.
    """
    fig, axes = plt.subplots(2, 3, figsize=(FIG_WIDTH_CM * CM, FIG_HEIGHT_CM * CM),
                             layout="constrained")
    fig.get_layout_engine().set(w_pad=0.04, h_pad=0.06, wspace=0.06, hspace=0.08)
    for ax, (_, _, draw) in zip(axes.flat, PANELS):
        draw(ax)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    if clean:
        fig.draw_without_rendering()
        fig.set_layout_engine("none")
        for ax in axes.flat:
            strip(ax)
        unique_ids(fig)
        path = out_dir / f"{COMBINED_NAME}{CLEAN_SUFFIX}.svg"
        fig.savefig(path, transparent=True)
        written.append(path)
    else:
        unique_ids(fig)
        for ext in ("pdf", "svg", "png"):
            path = out_dir / f"{COMBINED_NAME}.{ext}"
            fig.savefig(path, dpi=PNG_DPI if ext == "png" else None)
            written.append(path)
    plt.close(fig)
    return written


def make_panels(out_dir: Path, *, clean: bool = False) -> list[Path]:
    """One SVG per panel, every one with the same page and the same axes box.

    The axes sit at a fixed position in centimetres rather than wherever a
    layout engine puts them, so the plot areas line up when the panels are
    placed side by side - and a clean panel lines up with its labelled one.
    """
    panel_dir = out_dir / (PANEL_DIR_NAME + (CLEAN_SUFFIX if clean else ""))
    panel_dir.mkdir(parents=True, exist_ok=True)
    left, bottom, right, top = 1.45, 1.05, 0.35, 0.75   # margins, cm
    rect = [left / PANEL_WIDTH_CM, bottom / PANEL_HEIGHT_CM,
            1 - (left + right) / PANEL_WIDTH_CM, 1 - (bottom + top) / PANEL_HEIGHT_CM]
    written = []
    for letter, name, draw in PANELS:
        fig = plt.figure(figsize=(PANEL_WIDTH_CM * CM, PANEL_HEIGHT_CM * CM))
        ax = fig.add_axes(rect)
        draw(ax)
        if clean:
            strip(ax)
        unique_ids(fig)
        path = panel_dir / f"panel_{letter}_{name}.svg"
        fig.savefig(path, transparent=True)
        plt.close(fig)
        written.append(path)
    return written


def caption_note() -> str:
    g = config.REDUCTION_GATE
    return (
        f"Not shown: ocean cells are a fixed barrier of {config.BARRIER_COST:g} "
        f"(maximum operator), and roads and forest trails (and bridges) reduce the "
        f"cost towards a minimum of {config.ROAD_TRAIL_COST:g} (minimum operator), "
        f"gated so the reduction fades out above about {g['slope_threshold']:g}° "
        f"slope and in avalanche terrain."
    )


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    only = ap.add_mutually_exclusive_group()
    only.add_argument("--panels-only", action="store_true", help="only the per-panel SVGs")
    only.add_argument("--combined-only", action="store_true", help="only the 2 x 3 figure")
    ap.add_argument("--no-clean", action="store_true",
                    help="skip the clean SVGs (curves, axes and tick numbers only)")
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = ap.parse_args(argv)

    apply_overrides(PARAM_OVERRIDES)
    if config.PROFILE:
        print(f"Using profile {config.PROFILE}")
    style()

    combined = MAKE_COMBINED and not args.panels_only
    panels = MAKE_PANELS and not args.combined_only
    clean = MAKE_CLEAN and not args.no_clean
    written = []
    if combined:
        written += make_combined(args.out_dir)
        if clean:
            written += make_combined(args.out_dir, clean=True)
    if panels:
        written += make_panels(args.out_dir)
        if clean:
            written += make_panels(args.out_dir, clean=True)
    for path in written:
        print(f"wrote {path}")
    print()
    print(caption_note())


if __name__ == "__main__":
    main()

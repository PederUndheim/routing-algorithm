# Korridorjustering

The pass over the corridors after each consensus meeting, until every corridor
is as it should be in production: its width, its model, its class if it differs
from the consensus, and the tour edits made in ArcGIS (a new midpoint, a moved
end, a split, a deletion) - routed again, merged and checked. What comes out is
the whole final corridor set in one folder, `data/adjust/final/`, ready for the
final build.

Localhost only: it needs this PC's rasters, the GRASS routing and tours.gpkg as
edited in ArcGIS. It reads the consensus and the validation (backups fetched
from the live apps) and never writes to either app. What is decided here is
`data/adjust/adjust.json` (git-ignored, like all of `data/`).

## The loop after every consensus meeting

The help window in the app (keyboard button) says the same.

1. **Hent ferske data** (list, top). Fetches the consensus and the validation
   from the live apps - once the settings below are in place.
2. **Round 1 - Gjennomgang.** List → *Arbeid fra konsensus*, pick the meeting.
   Per corridor: *Ingen endring*, or the class / width / model it gets, and
   what you fix in ArcGIS - click *Fikset i ArcGIS* and write the new tour ids
   (a midpoint: all the tours, which become one corridor; a split: the tours
   of each half). *Bare ekspertmerknad* holds corridors with only an expert's
   note.
3. **Route again.** Save tours.gpkg in ArcGIS, then list → *Neste runde* →
   *Rut på nytt* (or from `skimap/` in Git Bash:
   `bash adjust_app/scripts/route_all.sh`, then *Les inn turer og ruter*).
   1-15 minutes. It routes the tours new or moved since the last run, every leg
   of the road-model corridors in those models, the legs of a corridor still
   in the loop also in the model it was built with (max2, more_tracks_10_walk ...), makes the wide bands, merges,
   checks and rewrites `data/adjust/final/`. The button shows the step and
   reads the routes in by itself when done; log in
   `data/adjust/ruting/logs/route_all.log`. Use it again whenever round 2
   brings new legs.
4. **Round 2 - Legger.** List → *Neste runde* → *Trenger arbeid*: per tour a
   model and a width; the lower map shows the corridor merged from its legs;
   *Leggene er ferdige*. A tour edited again later brings its corridor back.
5. **Check.** *Sammenslått med merknad* and *Advarsel* empty or deliberate;
   *Turer uten korridor* (above the list) known.
6. **Collect.** `& $py -m adjust_app.final_set` (route_all.sh ends with it) →
   `data/adjust/final/`.

Repeat for the next meeting. Everything builds up in the same files - the
rounds are not separate.

When every corridor is fixed: the final build (not built yet) - decide the
class rule for the final set (the consensus, a class set here, a split tour's
class; `korridorer.csv` has all of them side by side with the review colour),
then write the production set from `data/adjust/final/` and update the map
layers and tiles.

## Setup

From `skimap/`, with QGIS's Python:

```powershell
$py = "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat"
& $py -m adjust_app.backend.server                 # the API, :8793
cd adjust_app\frontend; npm install --ignore-scripts; npm run dev   # http://localhost:5177
```

Start Vite from a `C:\...` path (upper-case drive), not `c:\...` - from the
lower-case one it serves a stale stylesheet.

**Hent ferske data** needs the live apps' addresses and admin keys as Windows
user variables, set once in PowerShell (never in the repo):

```powershell
setx CONSENSUS_API "https://<the consensus API>"
setx CONSENSUS_ADMIN_KEY "<its admin key>"
setx VALIDATION_API "https://<the validation API>"
setx VALIDATION_ADMIN_KEY "<its admin key>"
```

No restart needed; the server reads them at the click. Without them the button
says what is missing; `& $py -m consensus_app.admin backup` and
`validation_app.admin backup` with `--api` / `--key`, then a server restart,
do the same by hand.

## The page

Two map panes on the same view: **Nå** (the corridor in the final set now) on
top, **Valgt** below - what is chosen: the band at the chosen width/model, or
for a corridor built from legs the merged result (click a tour number in
Legger for one leg alone). Middle column: the consensus (class, width, Videre
arbeid, comment) and the meeting's three experts, read-only.

Right column:

- **Ingen endring** (N).
- **Kart**: basemap, steepness, track data.
- **Legger** (re-routed, split or multi-tour corridors): each tour with its
  status (uendret / endret i ArcGIS / ny tur), a model and a width line. A tour
  takes its own setting, else the corridor's (Bredde / Modell), else what it
  has now; an edited or new tour has no "now" and needs a model. Only models
  with a route made from the tour as it is now are offered. Below: what the
  merge found, and the area against now. *Leggene er ferdige*.
- **Klasse**: the consensus's, hatched, unless another is clicked (solid, *satt
  her*).
- **Bredde**: slack as % of the tour's cost, narrow to the left, *nå* under the
  current. Solid dots exist: 5/10/20/30 % on disk, the other steps under 20 %
  cut exactly from the standard band (checked against routed bands), and
  25/35/40/50 % for the tours routed by route_wide. Hatched: made at the next
  routing.
- **Modell**.
- **Fikset i ArcGIS**: a button per edit, with the new tour ids. *Del i to
  turer* shows the consensus's two tours with their class (hatched unless set
  here) and an id field each.
- **Notat**.

The list: *Neste runde* (every corridor that changes, or whose tours were
edited) with *Trenger arbeid* = *Venter på ruting*, *Velg modell*, *Sjekk
leggene*, *Advarsel*; *Sammenslått med merknad*, *Satt sammen av legger*,
*Klar*; and by what the corridor becomes (*Rutes på nytt*, *Deles*, *Slettes*,
*Bredde/modell/klasse*). Then *Arbeid fra konsensus*, *Bare ekspertmerknad*,
*Alle med innspill*, *Alle*, by meeting and region. The data's age and *Hent
ferske data* under the filters.

What a corridor becomes (backend/legs.py): *uendret*; *ny bredde/modell/klasse*
(same tours); *rutes på nytt* (built from the tours named in its fixes);
*deles i to* (tour 1 keeps the id, tour 2 gets a provisional new id after the
highest - ids are settled at the final build); *slettes* (its id becomes a gap).

## Folders

```
adjust_app/
  backend/inputs.py      consensus + experts + meetings + id_map, read-only
  backend/fresh.py       Hent ferske data: new backups from the live apps
  backend/corridors.py   the final corridor and every model's band, at any width
  backend/legs.py        what each corridor becomes, tour by tour; fresh routes
  backend/merge.py       a corridor merged from its legs, and the checks
  backend/store.py       data/adjust/adjust.json, a row per corridor + history
  backend/server.py      the API on :8793
  backend/reroute.py     Rut på nytt: route_all.sh run by the API
  scripts/route.sh       route edited/new tours in the four models
  scripts/route_all.sh   route.sh + plan + route_wide + merge_all + final_set
  route_wide.py          the 25-50 % bands for the legs
  route_models.py        named corridors in the road models (Vei/sti-modell)
  route_lab.py           named corridors in a lab model (more_tracks_*), tiles built as needed
  route_own.py           legs still in the loop, also in the model their corridor was built with
  plan.py                data/adjust/plan.json: every changed corridor's legs
  merge_all.py           merge + check all; --sheets: a picture per corridor
  final_set.py           data/adjust/final/: the whole final set
  export.py              round 1 as a spreadsheet
  frontend/              Vite + React + Leaflet on :5177

data/adjust/
  adjust.json            what is decided (the one file that matters; backup/)
  plan.json              every changed corridor's legs
  ruting/                logs/, wide/<model>/ (25-50 % bands),
                         tours_at_final_build.gpkg (tours.gpkg as the final set
                         was built from it - what "endret i ArcGIS" compares with)
  sammenslatt/           <id>.tif/.png/.json merged corridors, report.json, sheets/
  final/                 the whole final set: corridors/<id>.tif, korridorer.json,
                         korridorer.csv, legger.csv, korridorer.gpkg, LESMEG.txt
  cache/, export/        pictures and cut bands; round-1 spreadsheets
```

Routing models for edited tours: forest_1_2, forest_1_2 with r.walk, 3.0/3.0
(`baseline`) and no_tracks (route.sh; `MODELS="x y" bash ...` for others).
Each runs in its own GRASS mapset (adj_<model>), so a routing job of your own in
PERMANENT is not disturbed. The other review models keep the old route of an
edited tour and are never offered for it.

Vei/sti-modell (2026-12-01): forest_1_2_road and forest_1_2_road_walk - roads,
forest trails and bridges keep their full reduction on steep and exposed ground
(no reduction gate, barriers not put back, road tunnels left out). Never routed
for every tour, only for corridors asked for:
`& $py -m adjust_app.route_models --corridor 315 920 [--wide]`, then Les inn turer
og ruter. No panel of its own (user, 2026-12-02): the models show up in the Modell
and Legger dropdowns for the corridors routed. Logs in ruting/logs/.

Vei/sti overalt (2026-12-03): forest_1_2_road_trail and _walk, lab models
(data/test/lab/) - as the Vei/sti-modell, but tractor roads and trails reduce
outside forest too (`tractorroad_trail`, not `tractorroad_trail_forest`). Its
surface covers only the tiles its tours reach (corridors 315 and 957 first);
more corridors with `& $py -m adjust_app.route_lab forest_1_2_road_trail
--corridor <ids>` and the same for `_walk` (tiles built as needed). No 25-50 %
bands, as for every lab model.

## Commands

```powershell
& $py -m adjust_app.plan               # data/adjust/plan.json + a summary
& $py -m adjust_app.route_wide <model> # 25-50 % bands (track_variants names)
& $py -m adjust_app.merge_all --sheets # merge + check every leg corridor
& $py -m adjust_app.final_set          # data/adjust/final/
& $py -m adjust_app.export             # round 1 as data/adjust/export/justering_<time>.xlsx
```

## Keyboard

| | |
|---|---|
| ← → | previous / next in the list |
| N | Ingen endring on/off |
| Space | show / hide track data |

# Kvalitetssjekk av korridorer

A public app for checking the corridor map. People who know an area look
through its corridors and, where they think something is wrong, say so: the
KAST class the corridor should have, and/or a comment. Everything else they
can just look at.

It is a separate app from `validation_app` and `consensus_app`, with its own
API, storage and access code. It reads nothing of theirs.

```
qc_app/
  prepare.py        the corridors as they stand now -> frontend/public/corridors/ + backend/corridors.json
  admin.py          export the spreadsheet, take a backup
  Dockerfile        the API image
  backend/          server.py, store.py (Azure Tables / file), feedback.py (users, fields), snapshots.py
  frontend/         Vite + React + Leaflet, styled as the validation and consensus apps
```

## What was decided

The user's choices (2026-12-01). Don't revisit them in passing.

- **One shared access code, no passwords.** The code is an Azure secret and
  is never written into the repo.
- **Users:** everyone sees every user. *Ny bruker* asks only "Hva heter du?"
  and then which regions to look at (any number, or *Velg alle*; NVE
  regions in map order).
  The regions can be changed later (*Regioner* in the footer). Everything a
  user does is stored under their name. The browser remembers who you are.
  There is no test user (removed 2026-12-03); its old id `test` is never
  listed or exported.
- **Class names:** KAST's own, never the colours: Enkelt (1), Utfordrende (2),
  Komplekst (3), Ekstremt (4) (2026-12-02), in the app and the export.
- **The corridors:** drawn in their KAST class colour (the class .lyrx, as
  the hazard map draws them), at 50 % opacity.
- **The big map is the base** (2026-12-02): it always fills the map area,
  Norgeskart (or whatever Kartlag says); zoom out stops at 5. Zoomed in past
  7: one tile layer of every corridor in the country, so colours never
  blend. Where corridors overlap, **the easiest lies on top and the one
  under it is not cut** (each class raster is just the strongest of its
  corridors per cell, stacked black, red, blue, green - prepare.py, "The
  tiles"; not overlap.write_classes, which cuts). At 7 and further out, the
  user's corridors as their outlines, solid in the class colour, easiest
  on top, on one layer at 50 % - again no blending. Hover shows only a small label with the number ("112", no class, no outline);
  **one click opens the corridor window**. A corridor outside the user's
  regions is labelled so ("utenfor regionene dine") and does not open.
  NVE's forecast regions are drawn as dashed dark blue borders on both maps, with
  their names on the big map between zoom 7 and 10 (`regions.json`,
  `prepare.py --regions-only`). The ones with the
  user's feedback carry an orange dot. The app opens here, fitted to the
  user's regions, with nothing open.
- **The corridor window:** over the big map, a little inside it, so it reads
  as a window. Only that corridor, framed to fit, on the layers Kartlag
  sets. A click in the list or on the big map, or ← →, shows another in the
  same window. Closed with *Lukk*, Esc or a click on the map around it; the
  big map is then left where that corridor is, so its neighbours are next.
  On a phone it fills the map area.
- **Sidebar, nothing open:** the corridor list with its filters, under
  *Kartlag* (open; *Skjul* folds it to its title).
- **Sidebar, a corridor open:** the top bar as before (← →, and the list
  button, which shows the list without closing the window), *Kartlag*,
  then the map's KAST class as a read-only row of four (main class
  only, no −/0/+). Below a dividing line, *Din tilbakemelding*:
  - *Foreslått endring av KAST-klasse*: four boxes for the main class the
    corridor should have.
    Picking the map's own class shows an error and saves nothing; the API
    refuses it too.
  - *Kommentar*: on the class or anything else.

  A corridor with either one counts as having feedback. There is no
  "looks fine" button: people look at the map and only go into the ones
  they think are wrong.
- **List filters:** region (among the user's), KAST class, and status
  *Alle / Endret klasse / Kommentar*.
- **Keys:** ← → and Space (spordata), nothing else (and Esc closes).
- **Each user sees only their own feedback.**

## Which corridors, which class

The newest there is (`prepare.py`): every corridor of `data/adjust/final`.
Corridors from a meeting that has been through Justering get the shape there
and the class by `adjust_app.final_map`'s rule. Those from a meeting still in
`final_map.PENDING_MEETINGS` (30 Nov when this was built) get the
corridors_final shape and the class from the newest consensus backup. Re-run
it after the next Justering round, then push:

```powershell
& $py -m qc_app.prepare                 # pictures, outlines, class rasters, tiles
& $py -m qc_app.prepare --tiles-only    # just the class rasters (data/qc/colored_corridors) and tiles
```

The tiles are this app's own: the class rasters go to `data/qc/`, never to
`data/colored_corridors` (the skimap app's map).

Feedback is stored by corridor id, so ids must not be renumbered (see the
corridor-removals note: remove by leaving a gap).

## Run locally

From `skimap/`, with QGIS's Python:

```powershell
$py = "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat"
& $py -m qc_app.backend.server          # :8795, file store in data/qc, code "dev"
cd qc_app\frontend; npm install --ignore-scripts; npm run dev   # :5179
```

Tests: `& $py -m unittest tests.test_qc_backend`, and `npm test` in `frontend/`.

## Deploy (first time)

1. Push to main. `deploy-qc-api.yml` builds and pushes
   `ghcr.io/pederundheim/skimap-kvalitet-api`. On GitHub, open the package
   (profile > Packages) and set it to **public**. It is code only.
2. In Cloud Shell, run `bash qc.sh storage`.
3. In Cloud Shell, run `QC_ACCESS_CODE='<code>' bash qc.sh app`. It prints
   the API address and the admin key. Keep the admin key.
4. Check it with `curl https://<api>/health`. It should say
   `"corridors": 1011`.
5. In GitHub, go to Settings > Secrets and variables > Actions > Variables
   and add `QC_API_URL` = the API address. Then re-run *Deploy skimap
   frontend to GitHub Pages*. The app is at
   https://pederundheim.github.io/routing-algorithm/kvalitetssjekk/

After that, pushes deploy themselves.

## Admin

```powershell
$env:QC_API = "<API address>"
$env:QC_ADMIN_KEY = "<admin key>"
& $py -m qc_app.admin export      # -> data/qc/export/kvalitet_<time>.xlsx
& $py -m qc_app.admin backup      # -> data/qc/backup/kvalitet_<time>.json
```

The export has the sheets *Tilbakemeldinger* (one row per user per
corridor), *Per korridor*, *Brukere* and *Historikk* (every write).

## Open to anyone with the code

The code will be passed around, so the API limits what a stranger can do:
at most 20 new users an hour from one address and 2000 in all, names of 60
characters and comments of 4000, and feedback only on corridors that are on
the map. Users can act as each other (there are no passwords); history keeps
every write, so anything can be traced and undone from a backup.

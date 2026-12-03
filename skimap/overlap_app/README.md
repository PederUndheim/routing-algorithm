# Overlappvalg

Which overlap rule draws a corridor best where it shares ground with an easier
one, corridor by corridor, so a rule (or a default plus exceptions) for the
final map can be made from real choices instead of tuning by eye.

Localhost only, old repo only. Reads the interim final map's input
(`data/adjust/final`, classes as `adjust_app.final_map`), writes nothing there.
Built like Korridorjustering: a standard-library backend and a Vite/React
frontend in the same style.

## Run

From `skimap/`, with QGIS's Python:

```powershell
$py = "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat"
& $py -m overlap_app.build --meeting m20261123 --n 25 --ids 1030   # the cases (~5 min)
& $py -m overlap_app.backend.server                                # the API, :8797
cd overlap_app\frontend; npm install --ignore-scripts; npm run dev  # http://localhost:5178
```

Start Vite from a `C:\...` path (upper-case drive), as for the other apps.

`build` picks the corridors of that meeting that overlap an easier one (at
least 1 ha), spread over how much of each is under the easier one, and draws
the five presets. A case where all presets draw the same is skipped. A corridor
still being worked on in Justering (no tif, a tour with no line) is left out of
the map and named in the summary.

The two meeting buttons: meeting 1 (m20261123) is finished and has cases.
Meeting 2 (m20261130) is built the same way once its corridors have classes
(`--meeting m20261130`); until then its corridors are purple and are not cases.

## The page

The map side shows the rule's map for the case (the corridors as in the other
apps, in their class colours), with a thin outline round each corridor as it
looks on its own: what is inside an outline and no longer coloured is what the
rule took away. Space flips to the overlap itself (the corridors on top of each
other, easier on top); T shows both; F hides the side panel.

A configuration is three settings, all in `backend/engine.py`:

- **Utoning utenfor lettere bånd** (`reach`): how far outside an easier
  corridor's solid band a shared trail still fades the harder one - only under
  it, 50/100/250/500 m, or along the whole shared stretch (the classic rule).
- **Fjern smale kanter** (`rim`): harder strips thinner than this beside an
  easier band are removed; wider ground (a lobe) stays.
- **Delt grunn etter skillet** (`share`): who gets ground two corridors still
  both cover. The easier where it is solid (the old rule); the easier out to
  where its colour is full (0.15) or nearly so (0.10), with the old rule
  below that; the easier all the way out to its faint visible edge (the
  harder only where it is alone); or the corridor whose route is nearest
  (`blend_share`).

Presets A-E all use "nesten ut" (easier out to 0.10, where its ramp is still
84 % opaque), so the easier keeps nearly its whole band with no see-through
ring between it and the harder one (the user's wish, 11-27). They differ in
the fade: A classic (the whole shared stretch), B only under the easier, C/D
100/250 m outside it, E as B plus 100 m rims. The other share settings are
one `N` away.
After adding a preset, `-m overlap_app.build --fill` draws it
for the existing cases. Any other combination is drawn
by the server the first time it is asked for (a few seconds), then cached.

**Best** marks the configuration for the corridor, **Også OK** every other that
would also be fine - the OK marks are what show whether one rule works
everywhere. Saved at once to `data/overlap_review/choices.json`; re-running
`build` never touches it. *Oppsummering* (in the list) counts best/OK per
configuration, which corridors each is not OK in, and the best pairs (a default
plus an exception).

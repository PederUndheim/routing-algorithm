#!/usr/bin/env bash
# Korridorjustering round 2, 2026-11-24: route the tours added and moved in
# ArcGIS during round 1 (1425-1464 new, 27 with a moved end, 85 deleted)
# through the three models the user wants to choose between per leg:
# forest_1_2, forest_1_2_walk, baseline_no_edge (3.0/3.0), and no_tracks
# (added 2026-11-24 on request). MODELS="no_tracks" bash route.sh for one.
# A full run per model: prune_stale drops the moved/deleted tours' routes and
# corridors, resume skips every unchanged tour, so only the changed ones route.
# Own mapset per model (they run in parallel); --no-merge because ArcGIS may
# hold the models' corridors_all.tif open and the app does not need it.
# Then very_narrow (5 %) is derived for the new routes, as in round 3.
# Resumable: re-run and it skips what is done. Logs + progress.log beside it.
# NOT forest_1_2_road / forest_1_2_road_walk (2026-12-01): here they would route
# every tour; they route only named corridors (-m adjust_app.route_models).

cd /c/Users/pund/Desktop/routing_algorithm_repo/skimap || exit 1
PY="/c/Program Files/QGIS 4.2.0/bin/python-qgis.bat"
LOG=data/adjust/ruting/logs
mkdir -p "$LOG"

step() {
  local name=$1; shift
  echo "$(date '+%F %T') START $name" >> "$LOG/progress.log"
  "$PY" -m "$@" > "$LOG/$name.log" 2>&1 < /dev/null
  local rc=$?
  echo "$(date '+%F %T') END   $name rc=$rc" >> "$LOG/progress.log"
  return $rc
}

for model in ${MODELS:-forest_1_2 forest_1_2_walk baseline_no_edge no_tracks}; do
  ( step "route_$model" skimap.track_variants route "$model" --no-merge --mapset "adj_$model" &&
    step "bands_$model" skimap.corridor_bands derive "data/test/track_variants/$model" --width very_narrow ) &
done
wait
echo "$(date '+%F %T') ALL DONE" >> "$LOG/progress.log"

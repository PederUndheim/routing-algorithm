#!/usr/bin/env bash
# Round 2, after the legs were chosen (2026-11-24): first the tours edited in
# ArcGIS since route.sh (route.sh again - only stale tours route), then the
# wide bands (25/35/40/50 %) for every leg of a re-routed or split corridor,
# into data/adjust/ruting/wide/<model>/ (adjust_app.route_wide). Resumable.
cd /c/Users/pund/Desktop/routing_algorithm_repo/skimap || exit 1
PY="/c/Program Files/QGIS 4.2.0/bin/python-qgis.bat"
LOG=data/adjust/ruting/logs
bash adjust_app/scripts/route.sh
"$PY" -m adjust_app.plan > "$LOG/plan.log" 2>&1 < /dev/null
# forest_1_2_road(_walk) never for every tour (see route.sh): only the
# corridors that already have a leg routed in them get ALL their legs routed
# there, wide bands included (user, 2026-12-02). New corridors for the road
# models: `-m adjust_app.route_models --corridor ... --wide` by hand.
"$PY" -m adjust_app.route_models --routed --wide > "$LOG/route_models.log" 2>&1 < /dev/null
# A corridor still in the loop that was built with another model (max2,
# more_tracks_10_walk, ...): its legs in that model too (user, 2026-12-02).
"$PY" -m adjust_app.route_own > "$LOG/route_own.log" 2>&1 < /dev/null
for model in forest_1_2 forest_1_2_walk baseline_no_edge no_tracks; do
  ( echo "$(date '+%F %T') START wide_$model" >> "$LOG/progress.log"
    "$PY" -m adjust_app.route_wide "$model" > "$LOG/wide_$model.log" 2>&1 < /dev/null
    echo "$(date '+%F %T') END   wide_$model rc=$?" >> "$LOG/progress.log" ) &
done
wait
echo "$(date '+%F %T') WIDE DONE" >> "$LOG/progress.log"
# Then every leg corridor merged and checked, and the whole final set
# written to data/adjust/final/ (adjust_app.final_set).
"$PY" -m adjust_app.merge_all --sheets > "$LOG/merge_all.log" 2>&1 < /dev/null
"$PY" -m adjust_app.final_set > "$LOG/final_set.log" 2>&1 < /dev/null
echo "$(date '+%F %T') FINAL SET DONE" >> "$LOG/progress.log"

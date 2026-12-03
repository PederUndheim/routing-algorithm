"""How the validation experts rate, compared with each other and with the
consensus - for the consensus meetings and the article.

Reads only: a validation app backup (data/validation/backup/validering_*.json,
newest by default), the meetings and their corridor lists from
consensus_app/backend, and the corridor index for regions. From skimap/:

    python -m corridor_validation.expert_stats
    python -m corridor_validation.expert_stats --json out.json

Consensus. Each meeting corridor rated by all three gets one, from the
consensus app backup (data/consensus/backup/konsensus_*.json, newest by
default; --consensus picks another):
  meeting       the class the meeting set - a corridor that went to the
                meeting, or an auto one the review took back (overstyrt)
  auto          the median of the three verdicts on the 12-step scale, for
                the corridors the chosen rule classes automatically
                (majority + neighbour, Problematisk always to the meeting,
                Usikker only from the majority when the classes differ -
                "majority" + "lone" in consensus_rules.py, as the app)
  provisional   not settled yet: the median as a stand-in

Final set. The corridors as Justering left them (data/adjust/final/
korridorer.json, from adjust_app.final_set): removed ones out, a split's two
tours as two corridors. Class: set in Justering (own, or a split tour's own or
consensus) > the consensus above > the corridor review class.

Split corridors (user 2026-12-03). The experts rated a corridor that the
meeting then split in two, each half with its own class; the corridor's
overall consensus class was only set to get it marked done. So the split
corridors (split_ids: from the final set) are LEFT OUT of every comparison
with the consensus - single expert vs consensus, what the meeting decided,
the consensus mix, review class vs consensus - and their halves out of the
final set's comparisons with the consensus and the review class. They stay
in the expert-vs-expert agreement (alpha, unanimity, pairs): all three rated
the same whole corridor. `splitLeftOut` says how many.

Steps: green - = 0 .. black + = 11. A positive difference means harder.
"""

from __future__ import annotations

import argparse
import itertools
import json
import sqlite3
import statistics
from collections import Counter
from pathlib import Path
from typing import Any

from .consensus_rules import (BACKUPS, CLASS_RULES, CLASSES, EXPERT_NAMES, FLAG_RULES, IDS_FILE,
                              INDEX, MEETINGS, same_class, spread, step)

TEST_USER = "test"
RULE_CLASS, RULE_FLAGS = "majority", "lone"
CONSENSUS_BACKUPS = BACKUPS.parents[1] / "consensus" / "backup"
CORRIDORS = BACKUPS.parents[1] / "corridors_final" / "corridors_final.gpkg"
FINAL = BACKUPS.parents[1] / "adjust" / "final" / "korridorer.json"
MIN_PAIR = 20  # pairs with fewer corridors in common are left out

Verdict = dict[str, Any]


def _rule():
    c = next(t for i, _, _, t in CLASS_RULES if i == RULE_CLASS)
    f = next(t for i, _, t in FLAG_RULES if i == RULE_FLAGS)
    return lambda vs: c(vs) and not f(vs)


def wkappa(a: list[int], b: list[int], k: int) -> float | None:
    """Cohen's kappa with quadratic weights over k ordered categories."""
    n = len(a)
    if not n:
        return None
    w = [[(i - j) ** 2 / (k - 1) ** 2 for j in range(k)] for i in range(k)]
    obs = Counter(zip(a, b))
    ma, mb = Counter(a), Counter(b)
    po = sum(w[i][j] * c for (i, j), c in obs.items()) / n
    pe = sum(w[i][j] * ma[i] * mb[j] for i in range(k) for j in range(k)) / n ** 2
    return None if pe == 0 else 1 - po / pe


def fleiss(rows: list[list[int]], k: int) -> float | None:
    """Fleiss' kappa for a fixed number of raters per item."""
    if not rows:
        return None
    m = len(rows[0])
    counts = [[r.count(j) for j in range(k)] for r in rows]
    p_i = [(sum(c * c for c in row) - m) / (m * (m - 1)) for row in counts]
    p_bar = sum(p_i) / len(rows)
    p_j = [sum(row[j] for row in counts) / (len(rows) * m) for j in range(k)]
    pe = sum(p * p for p in p_j)
    return None if pe == 1 else (p_bar - pe) / (1 - pe)


def pct(a: int, b: int) -> float | None:
    return None if not b else round(100 * a / b, 1)


def kalpha(units: list[list[int]], metric: str) -> float | None:
    """Krippendorff's alpha (nominal, ordinal or interval) from a coincidence
    matrix; each unit is the list of values one corridor got."""
    units = [u for u in units if len(u) >= 2]
    if not units:
        return None
    o: Counter = Counter()
    for u in units:
        for a, b in itertools.permutations(range(len(u)), 2):
            o[(u[a], u[b])] += 1 / (len(u) - 1)
    n_c: Counter = Counter()
    for (a, _), w in o.items():
        n_c[a] += w
    vals = sorted(n_c)
    n = sum(n_c.values())

    def d(a: int, b: int) -> float:
        if metric == "nominal":
            return float(a != b)
        if metric == "interval":
            return float((a - b) ** 2)
        lo, hi = min(a, b), max(a, b)
        return (sum(n_c[g] for g in vals if lo <= g <= hi) - (n_c[a] + n_c[b]) / 2) ** 2

    do = sum(w * d(a, b) for (a, b), w in o.items()) / n
    de = sum(n_c[a] * n_c[b] * d(a, b) for a in vals for b in vals) / (n * (n - 1))
    return None if de == 0 else round(1 - do / de, 3)


def article_block(items: list[dict[str, Any]], follow: list[dict[str, Any]]) -> dict[str, Any]:
    """The headline numbers for the article, on corridors rated by all three.
    An item: steps {expert: step}, vs {expert: verdict}, cons (step), src, proj
    (corridor review class or None). follow: the consensus app rows."""
    n = len(items)
    if not n:
        return {"n": 0}
    cls_u = [[s // 3 for s in i["steps"].values()] for i in items]
    st_u = [list(i["steps"].values()) for i in items]
    kinds = [len(set(u)) for u in cls_u]
    pairs = [abs(a - b) for u in st_u for a, b in itertools.combinations(u, 2)]
    spreads = [max(u) - min(u) for u in st_u]
    bound = Counter()
    near = 0
    split_spread = Counter()
    for u, s in zip(cls_u, st_u):
        if len(set(u)) == 1:
            continue
        split_spread[min(max(s) - min(s), 5)] += 1
        if len(set(u)) == 2:
            if max(u) - min(u) == 1:
                bound[min(u)] += 1  # 0 green/blue, 1 blue/red, 2 red/black
            cnt = Counter(u)
            lone = next(x for x, k in zip(s, u) if cnt[k] == 1)
            near += min(abs(lone - x) for x, k in zip(s, u) if cnt[k] > 1) == 1
    whole = [i for i in items if not i.get("split")]   # split corridors: no consensus to compare with
    decided = [i for i in whole if i["src"] != "pending"]
    experts = list(dict.fromkeys(e for i in items for e in i["steps"]))
    doubt = [any(v.get("doubt") for v in i["vs"].values()) for i in items]
    split = [k > 1 for k in kinds]
    proj = [i for i in whole if i["proj"] is not None]
    pa = [i["proj"] for i in proj]
    pb = [i["cons"] // 3 for i in proj]
    rows = [r for r in follow]
    return {
        "n": n, "decided": len(decided), "splitLeftOut": n - len(whole),
        "allSame": pct(kinds.count(1), n), "twoOne": kinds.count(2), "threeWay": kinds.count(3),
        "withinOne": pct(sum(max(u) - min(u) <= 1 for u in cls_u), n),
        "fleiss": None if not cls_u else round(fleiss(cls_u, 4), 3),
        "alphaNominal": kalpha(cls_u, "nominal"), "alphaOrdinal": kalpha(cls_u, "ordinal"),
        "alphaOrdinal12": kalpha(st_u, "ordinal"), "alphaInterval12": kalpha(st_u, "interval"),
        "pairExact": pct(sum(d == 0 for d in pairs), len(pairs)),
        "pairWithin1": pct(sum(d <= 1 for d in pairs), len(pairs)),
        "pairMeanAbs": round(statistics.mean(pairs), 2),
        "spread": [pct(sum(min(s, 4) == k for s in spreads), n) for k in range(5)],
        "boundaries": [bound[0], bound[1], bound[2]],
        "splitSpread": [split_spread[k] for k in range(1, 6)], "splits": sum(split),
        "nearLine": near,
        "unanimousBy": [[sum(1 for i, k in zip(items, kinds) if not i.get("split") and i["cons"] // 3 == c and k == 1),
                         sum(1 for i in whole if i["cons"] // 3 == c)] for c in range(4)],
        "consMix": [sum(1 for i in whole if i["cons"] // 3 == c) for c in range(4)],
        "single": [{"name": EXPERT_NAMES[e], "n": sum(1 for i in decided if e in i["steps"]),
                    "same": pct(sum(1 for i in decided if e in i["steps"] and i["steps"][e] // 3 == i["cons"] // 3),
                                sum(1 for i in decided if e in i["steps"]))} for e in experts],
        "doubtSplit": pct(sum(s for s, d in zip(split, doubt) if d), sum(doubt)),
        "plainSplit": pct(sum(s for s, d in zip(split, doubt) if not d), n - sum(doubt)),
        "doubtN": sum(doubt),
        "problematic": sum(any(v.get("problematic") for v in i["vs"].values()) for i in items),
        "tooWide": sum(any(v.get("size", 0) < 0 for v in i["vs"].values()) for i in items),
        "tooWide2": sum(sum(v.get("size", 0) < 0 for v in i["vs"].values()) >= 2 for i in items),
        "tooNarrow": sum(any(v.get("size", 0) > 0 for v in i["vs"].values()) for i in items),
        "follow": {k: sum(bool(r.get(k)) for r in rows) for k in ("midpoint", "endpoint", "split", "other", "remove")}
                  | {"narrowed": sum(r.get("size", 0) < 0 for r in rows), "widened": sum(r.get("size", 0) > 0 for r in rows)},
        "project": None if not proj else {
            "n": len(proj), "same": pct(sum(a == b for a, b in zip(pa, pb)), len(proj)),
            "within1": pct(sum(abs(a - b) <= 1 for a, b in zip(pa, pb)), len(proj)),
            "wkappa": round(wkappa(pa, pb, 4), 3), "meanDiff": round(statistics.mean(a - b for a, b in zip(pa, pb)), 2),
            "harder": sum(a > b for a, b in zip(pa, pb)), "softer": sum(a < b for a, b in zip(pa, pb)),
            "mix": [pa.count(c) for c in range(4)],
            "confusion": [[sum(1 for a, b in zip(pa, pb) if a == r and b == c) for c in range(4)] for r in range(4)],
        },
    }


def load_project() -> dict[int, int]:
    """Corridor review class (corridors_final colour) per corridor."""
    if not CORRIDORS.exists():
        return {}
    con = sqlite3.connect(f"file:{CORRIDORS.as_posix()}?mode=ro", uri=True)
    try:
        return {int(c): CLASSES.index(k) for c, k in con.execute("select corridor_id, colour from corridors")}
    finally:
        con.close()


def expert_profile(vs: dict[int, Verdict]) -> dict[str, Any]:
    steps = [step(v) for v in vs.values()]
    return {
        "n": len(vs),
        "classes": [sum(1 for v in vs.values() if v["kast"] == k) for k in CLASSES],
        "subs": [sum(1 for v in vs.values() if v.get("sub", 0) == s) for s in (-1, 0, 1)],
        "doubt": sum(1 for v in vs.values() if v.get("doubt")),
        "problematic": sum(1 for v in vs.values() if v.get("problematic")),
        "smaller": sum(1 for v in vs.values() if v.get("size", 0) < 0),
        "bigger": sum(1 for v in vs.values() if v.get("size", 0) > 0),
        "meanStep": round(statistics.mean(steps), 2) if steps else None,
    }


def pair_stats(x: dict[int, Verdict], y: dict[int, Verdict]) -> dict[str, Any] | None:
    common = sorted(x.keys() & y.keys())
    if len(common) < MIN_PAIR:
        return None
    sa = [step(x[c]) for c in common]
    sb = [step(y[c]) for c in common]
    ca = [s // 3 for s in sa]
    cb = [s // 3 for s in sb]
    d = [a - b for a, b in zip(sa, sb)]
    n = len(common)
    return {
        "n": n,
        "exact": pct(sum(1 for v in d if v == 0), n),
        "sameClass": pct(sum(1 for a, b in zip(ca, cb) if a == b), n),
        "within1": pct(sum(1 for v in d if abs(v) <= 1), n),
        "within2": pct(sum(1 for v in d if abs(v) <= 2), n),
        "meanDiff": round(statistics.mean(d), 2),
        "meanAbs": round(statistics.mean(abs(v) for v in d), 2),
        "meanDiffClass": round(statistics.mean(a - b for a, b in zip(ca, cb)), 2),
        "kappaClass": round(wkappa(ca, cb, 4), 3),
        "kappaStep": round(wkappa(sa, sb, 12), 3),
        "confusion": [[sum(1 for a, b in zip(ca, cb) if a == i and b == j) for j in range(4)]
                      for i in range(4)],
    }


def consensus_of(cons: dict[int, dict[str, Any]], c: int, med: int, auto: bool) -> tuple[int, str]:
    """(step, source) of a corridor's consensus - see the module docstring."""
    row = cons.get(c, {})
    if row.get("kast"):
        return CLASSES.index(row["kast"]) * 3 + row.get("sub", 0) + 1, (
            "override" if row.get("reopened") else "meeting")
    if auto and not row.get("reopened"):
        return med, "auto"
    return med, "pending"


def consensus_stats(full: list[int], experts: list[str], rated: dict[str, dict[int, Verdict]],
                    target: dict[int, int], source: dict[int, str], auto: dict[int, bool]) -> dict[str, Any]:
    """What the consensus came to, and what the meeting did with the corridors
    it decided."""
    sources = Counter(source[c] for c in full)
    decided = [c for c in full if source[c] != "pending"]
    by_source = {s: [sum(1 for c in full if source[c] == s and target[c] // 3 == k) for k in range(4)]
                 for s in ("auto", "meeting", "override", "pending")}
    # Corridors the meeting itself decided: did it land on the median, inside
    # the experts' range, with the majority?
    met = {"n": 0, "atMedian": 0, "medianClass": 0, "inRange": 0, "harder": 0, "softer": 0,
           "withMajority": 0, "majorityN": 0, "diffs": []}
    over = {"n": 0, "sameStep": 0, "sameClass": 0, "harderClass": 0, "softerClass": 0}
    for c in full:
        if source[c] not in ("meeting", "override"):
            continue
        steps = sorted(step(rated[e][c]) for e in experts)
        med, t = steps[1], target[c]
        met["n"] += 1
        met["atMedian"] += t == med
        met["medianClass"] += t // 3 == med // 3
        met["inRange"] += steps[0] <= t <= steps[-1]
        met["harder"] += t > med
        met["softer"] += t < med
        met["diffs"].append(t - med)
        (top, cnt), *_ = Counter(s // 3 for s in steps).most_common()
        if cnt >= 2:
            met["majorityN"] += 1
            met["withMajority"] += t // 3 == top
        if source[c] == "override":
            over["n"] += 1
            over["sameStep"] += t == med
            over["sameClass"] += t // 3 == med // 3
            over["harderClass"] += t // 3 > med // 3
            over["softerClass"] += t // 3 < med // 3
    n = met["n"]
    return {
        "sources": {s: sources.get(s, 0) for s in ("auto", "meeting", "override", "pending")},
        "decided": len(decided),
        "classes": [sum(1 for c in decided if target[c] // 3 == k) for k in range(4)],
        "classesBySource": by_source,
        "meetingDecided": {
            "n": n, "atMedian": pct(met["atMedian"], n), "medianClass": pct(met["medianClass"], n),
            "inRange": pct(met["inRange"], n), "outside": n - met["inRange"],
            "harder": met["harder"], "softer": met["softer"],
            "meanDiff": round(statistics.mean(met["diffs"]), 2) if n else None,
            "withMajority": pct(met["withMajority"], met["majorityN"]), "majorityN": met["majorityN"],
        },
        "override": {**over, "sameStepPct": pct(over["sameStep"], over["n"]),
                     "sameClassPct": pct(over["sameClass"], over["n"])},
    }


def meeting_stats(m: dict[str, Any], ids: list[int], rated: dict[str, dict[int, Verdict]],
                  regions: dict[int, str], cons: dict[int, dict[str, Any]],
                  project: dict[int, int] | None = None,
                  splits: set[int] | None = None) -> dict[str, Any]:
    experts = m["experts"]
    splits = splits or set()
    auto_rule = _rule()
    full = [c for c in ids if all(c in rated.get(e, {}) for e in experts)]
    whole = [c for c in full if c not in splits]   # the ones a consensus class can be compared with
    target: dict[int, int] = {}
    source: dict[int, str] = {}
    auto_of: dict[int, bool] = {}
    for c in full:
        vs_ = [rated[e][c] for e in experts]
        auto_of[c] = auto_rule(vs_)
        target[c], source[c] = consensus_of(cons, c, sorted(step(v) for v in vs_)[1], auto_of[c])
    per = {e: {"n": 0, "exact": 0, "sameClass": 0, "diffs": [], "alone": 0, "overruled": 0,
               "autoN": 0, "autoExact": 0, "doubtN": 0, "doubtAlone": 0, "plainN": 0,
               "plainAlone": 0, "mine": [], "theirs": [], "metN": 0, "metExact": 0,
               "metClass": 0, "metDiffs": []} for e in experts}
    split = 0          # corridors where the main classes are not all equal
    by_region: dict[str, dict[str, Any]] = {}
    any_doubt = {"n": 0, "split": 0}
    no_doubt = {"n": 0, "split": 0}
    auto_n = 0
    class_rows = []
    for c in full:
        vs = {e: rated[e][c] for e in experts}
        steps = {e: step(v) for e, v in vs.items()}
        med = sorted(steps.values())[1]
        tgt = target[c]
        decided_here = source[c] in ("meeting", "override")
        cls = {e: s // 3 for e, s in steps.items()}
        class_rows.append(list(cls.values()))
        counts = Counter(cls.values())
        is_split = len(counts) > 1
        split += is_split
        alone = None
        if len(counts) == 2:
            lone = next(k for k, n in counts.items() if n == 1)
            alone = next(e for e in experts if cls[e] == lone)
        auto = auto_of[c]
        auto_n += auto
        doubted = any(v.get("doubt") for v in vs.values())
        bucket = any_doubt if doubted else no_doubt
        bucket["n"] += 1
        bucket["split"] += is_split
        r = by_region.setdefault(regions.get(c, ""), {"n": 0, "same": 0, "auto": 0, "spreads": []})
        r["n"] += 1
        r["same"] += not is_split
        r["auto"] += auto
        r["spreads"].append(spread(list(vs.values())))
        for e in experts:
            p = per[e]
            p["alone"] += alone == e
            if vs[e].get("doubt"):
                p["doubtN"] += 1
                p["doubtAlone"] += alone == e
            else:
                p["plainN"] += 1
                p["plainAlone"] += alone == e
            if c in splits:
                continue
            p["n"] += 1
            p["exact"] += steps[e] == tgt
            p["sameClass"] += cls[e] == tgt // 3
            p["diffs"].append(steps[e] - tgt)
            p["mine"].append(steps[e])
            p["theirs"].append(tgt)
            if decided_here:
                p["metN"] += 1
                p["metExact"] += steps[e] == tgt
                p["metClass"] += cls[e] == tgt // 3
                p["metDiffs"].append(steps[e] - tgt)
            if auto:
                p["autoN"] += 1
                p["autoExact"] += steps[e] == med
                p["overruled"] += cls[e] != med // 3
    two_one = sum(1 for row in class_rows if len(Counter(row)) == 2)
    out_experts = []
    for e in experts:
        p = per[e]
        d = p["diffs"]
        out_experts.append({
            "id": e, "name": EXPERT_NAMES[e], "n": p["n"],
            "exact": pct(p["exact"], p["n"]), "sameClass": pct(p["sameClass"], p["n"]),
            "meanDiff": round(statistics.mean(d), 2) if d else None,
            "harder": pct(sum(1 for v in d if v > 0), p["n"]),
            "softer": pct(sum(1 for v in d if v < 0), p["n"]),
            "alone": p["alone"], "aloneOfSplits": pct(p["alone"], two_one),
            "autoN": p["autoN"], "autoExact": pct(p["autoExact"], p["autoN"]),
            "overruled": p["overruled"],
            "aloneWhenDoubt": pct(p["doubtAlone"], p["doubtN"]), "doubtN": p["doubtN"],
            "aloneWhenSure": pct(p["plainAlone"], p["plainN"]),
            "kappaClass": None if not d else round(wkappa([s // 3 for s in p["mine"]], [s // 3 for s in p["theirs"]], 4), 3),
            "kappaStep": None if not d else round(wkappa(p["mine"], p["theirs"], 12), 3),
            "confusion": [[sum(1 for a, b in zip(p["mine"], p["theirs"]) if a // 3 == i and b // 3 == j)
                           for j in range(4)] for i in range(4)],
            "metN": p["metN"], "metExact": pct(p["metExact"], p["metN"]),
            "metClass": pct(p["metClass"], p["metN"]),
            "metDiff": round(statistics.mean(p["metDiffs"]), 2) if p["metDiffs"] else None,
        })
    # class above / below the consensus, per expert
    for oe in out_experts:
        e = oe["id"]
        above = below = 0
        for c in whole:
            s = step(rated[e][c]) // 3
            above += s > target[c] // 3
            below += s < target[c] // 3
        oe["classAbove"], oe["classBelow"] = above, below
    regions_out = sorted(({
        "region": k, "n": v["n"], "same": pct(v["same"], v["n"]),
        "discuss": v["n"] - v["auto"], "discussPct": pct(v["n"] - v["auto"], v["n"]),
        "meanSpread": round(statistics.mean(v["spreads"]), 2),
    } for k, v in by_region.items()), key=lambda r: -(r["discussPct"] or 0))
    return {
        "id": m["id"], "label": m["label"], "experts": [EXPERT_NAMES[e] for e in experts],
        "corridors": len(ids), "full": len(full),
        "fleissClass": None if not class_rows else round(fleiss(class_rows, 4), 3),
        "allSame": pct(len(full) - split, len(full)), "twoOne": two_one,
        "threeWay": sum(1 for row in class_rows if len(Counter(row)) == 3),
        "auto": auto_n, "discuss": len(full) - auto_n,
        "doubt": {"withN": any_doubt["n"], "withSplit": pct(any_doubt["split"], any_doubt["n"]),
                  "withoutN": no_doubt["n"], "withoutSplit": pct(no_doubt["split"], no_doubt["n"])},
        "experts_": out_experts, "regions": regions_out,
        "splitLeftOut": len(full) - len(whole),
        "consensus": consensus_stats(whole, experts, rated, target, source, auto_of),
        "_items": [{"steps": {e: step(rated[e][c]) for e in experts}, "vs": {e: rated[e][c] for e in experts},
                    "cons": target[c], "src": source[c], "proj": (project or {}).get(c),
                    "split": c in splits} for c in full],
        "_follow": list(cons.values()),
        "_cons": {c: (target[c], source[c]) for c in full},
    }


def _step_of(k: dict[str, Any] | None) -> int | None:
    return None if not k or not k.get("kast") else CLASSES.index(k["kast"]) * 3 + (k.get("sub") or 0) + 1


def split_ids() -> set[int]:
    """The corridors Justering split in two (the final set's delt-1/delt-2 from)."""
    if not FINAL.exists():
        return set()
    d = json.loads(FINAL.read_text(encoding="utf-8"))
    return {c["from"] for c in d["corridors"] if c["status"] in ("delt-1", "delt-2")}


def final_block(cons: dict[int, tuple[int, str]]) -> dict[str, Any] | None:
    """The final set after Justering, against the consensus and the corridor
    review class. cons: (step, source) per corridor rated by all three."""
    if not FINAL.exists():
        return None
    d = json.loads(FINAL.read_text(encoding="utf-8"))
    rows = []
    for c in d["corridors"]:
        k = c["class"]
        parent = cons.get(c["from"])
        base = parent or (_step_of(k.get("consensus")), "pending")
        sp = k.get("split") or {}
        mine = _step_of(k.get("own")) or _step_of(sp.get("own")) or _step_of(sp.get("consensus"))
        if mine is not None:
            fin, src = mine, "justering"
        elif base[0] is not None:
            fin, src = base
        else:
            fin, src = None, "review"
        rev = CLASSES.index(k["review"]) if k.get("review") in CLASSES else None
        whole = c["status"] not in ("delt-1", "delt-2")   # a split half: nothing whole to compare with
        rows.append({"id": c["id"], "from": c["from"], "status": c["status"], "region": c["region"],
                     "cons": base[0] if whole else None, "consSrc": base[1], "final": fin, "src": src,
                     "review": rev if whole else None,
                     "where": sp.get("where", ""), "note": c.get("note", "")})
    src_n = Counter("meeting" if r["src"] == "override" else r["src"] for r in rows)
    known = [r for r in rows if r["final"] is not None]
    decided = [r for r in known if r["src"] != "pending" and r["review"] is not None]
    pa = [r["review"] for r in decided]
    pb = [r["final"] // 3 for r in decided]
    changed = [r for r in rows if r["src"] == "justering" or r["status"].startswith("delt")]
    return {
        "made": d.get("made"), "sources": d.get("sources"), "n": len(rows),
        "splitHalvesLeftOut": sum(1 for r in rows if r["status"] in ("delt-1", "delt-2")),
        "status": Counter(r["status"] for r in rows),
        "removed": [{"id": r["id"], "region": r["region"], "cons": _step_of(r["class"].get("consensus"))}
                    for r in d.get("removed", [])],
        "orphans": d.get("orphans", []),
        "src": src_n,
        "mix": [sum(1 for r in known if r["final"] // 3 == c) for c in range(4)],
        "mixDecided": [sum(1 for r in known if r["src"] != "pending" and r["final"] // 3 == c) for c in range(4)],
        "changed": [{k: r[k] for k in ("id", "from", "status", "cons", "consSrc", "final", "where")} for r in changed],
        "changedClass": sum(1 for r in changed if r["cons"] is not None and r["final"] // 3 != r["cons"] // 3),
        "changedStep": sum(1 for r in changed if r["cons"] is not None and r["final"] != r["cons"]),
        "review": None if not decided else {
            "n": len(decided), "same": pct(sum(a == b for a, b in zip(pa, pb)), len(decided)),
            "within1": pct(sum(abs(a - b) <= 1 for a, b in zip(pa, pb)), len(decided)),
            "wkappa": round(wkappa(pa, pb, 4), 3),
            "meanDiff": round(statistics.mean(a - b for a, b in zip(pa, pb)), 2),
            "harder": sum(a > b for a, b in zip(pa, pb)), "softer": sum(a < b for a, b in zip(pa, pb)),
            "confusion": [[sum(1 for a, b in zip(pa, pb) if a == r and b == c) for c in range(4)] for r in range(4)],
        },
    }


def analyse(backup: Path, consensus: Path | None = None) -> dict[str, Any]:
    dump = json.loads(backup.read_text(encoding="utf-8"))
    regions = {c["id"]: c["region"] for c in json.loads(INDEX.read_text(encoding="utf-8"))}
    rated: dict[str, dict[int, Verdict]] = {}
    for v in dump["current"]:
        # removed corridors (see corridor-removals) may still hold an old verdict
        if v["user"] != TEST_USER and v.get("kast") and int(v["corridor"]) in regions:
            rated.setdefault(v["user"], {})[int(v["corridor"])] = v
    order = [e for e in EXPERT_NAMES if e in rated]
    ids_of = json.loads(IDS_FILE.read_text(encoding="utf-8"))
    pairs = []
    for a, b in itertools.combinations(order, 2):
        s = pair_stats(rated[a], rated[b])
        if s:
            pairs.append({"a": EXPERT_NAMES[a], "b": EXPERT_NAMES[b], **s})
    cdump = json.loads(consensus.read_text(encoding="utf-8")) if consensus else {"current": []}
    cons: dict[str, dict[int, dict[str, Any]]] = {}
    for r in cdump["current"]:
        cons.setdefault(r["meeting"], {})[int(r["corridor"])] = r
    project = load_project()
    splits = split_ids()
    meetings = [meeting_stats(m, ids_of[m["id"]], rated, regions, cons.get(m["id"], {}), project, splits)
                for m in MEETINGS if not m.get("test")]
    article = [{"label": "Both meetings",
                **article_block([i for m in meetings for i in m["_items"]],
                                [r for m in meetings for r in m["_follow"]])}]
    for m in meetings:
        article.append({"label": m["label"], **article_block(m.pop("_items"), m.pop("_follow"))})
    final = final_block({c: v for m in meetings for c, v in m.pop("_cons").items()})
    return {
        "backup": backup.name, "dumpedAt": dump.get("dumpedAt"),
        "consensusBackup": consensus.name if consensus else None,
        "consensusDumpedAt": cdump.get("dumpedAt"),
        "experts": [{"id": e, "name": EXPERT_NAMES[e], **expert_profile(rated[e])} for e in order],
        "pairs": pairs,
        "meetings": meetings,
        "article": article,
        "final": final,
    }


def summarise(d: dict[str, Any]) -> None:
    print(f"Backup: {d['backup']}\n\nExperts")
    for e in d["experts"]:
        print(f"  {e['name']:8s} n={e['n']:4d} classes G/B/R/K={e['classes']} −/0/+={e['subs']} "
              f"usikker={e['doubt']} problematisk={e['problematic']} mean step={e['meanStep']}")
    print("\nPairs (row minus column)")
    for p in d["pairs"]:
        print(f"  {p['a']:8s} {p['b']:8s} n={p['n']:4d} exact={p['exact']}% class={p['sameClass']}% "
              f"≤1={p['within1']}% diff={p['meanDiff']:+} class diff={p['meanDiffClass']:+} "
              f"κw(class)={p['kappaClass']} κw(step)={p['kappaStep']}")
    for m in d["meetings"]:
        print(f"\n{m['label']} ({', '.join(m['experts'])}): {m['full']} of {m['corridors']} rated by all three, "
              f"Fleiss κ(class)={m['fleissClass']}, all same class {m['allSame']}%, 2+1 split {m['twoOne']}, "
              f"three classes {m['threeWay']}")
        for e in m["experts_"]:
            print(f"  {e['name']:8s} = consensus {e['exact']}%, class {e['sameClass']}%, diff {e['meanDiff']:+}, "
                  f"class above/below {e['classAbove']}/{e['classBelow']}, alone {e['alone']} ({e['aloneOfSplits']}% of 2+1), "
                  f"overruled {e['overruled']}, alone when Usikker {e['aloneWhenDoubt']}% (n={e['doubtN']}) vs {e['aloneWhenSure']}%, "
                  f"κw {e['kappaClass']}/{e['kappaStep']}, meeting-decided {e['metN']}: class {e['metClass']}% diff {e['metDiff']}")
        c = m["consensus"]
        print(f"  consensus sources {c['sources']}, classes G/B/R/K={c['classes']}")
    for a in d["article"]:
        print(f"\nArticle, {a['label']}: " + json.dumps({k: v for k, v in a.items() if k != "label"}, ensure_ascii=False))
    if d.get("final"):
        f = d["final"]
        print(f"\nFinal set ({f['made']}): {f['n']} corridors, sources {dict(f['src'])}, mix G/B/R/K={f['mix']}, "
              f"removed {[r['id'] for r in f['removed']]}, changed by Justering {len(f['changed'])} "
              f"(other class than consensus {f['changedClass']}, other step {f['changedStep']}), review {f['review']}")
    for m in d["meetings"]:
        c = m["consensus"]
        print(f"  meeting decided {c['meetingDecided']}")
        print(f"  overstyrt {c['override']}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backup", type=Path, help="default: newest in data/validation/backup")
    ap.add_argument("--consensus", type=Path, help="default: newest in data/consensus/backup")
    ap.add_argument("--json", type=Path, help="also write the numbers as JSON here")
    a = ap.parse_args()
    backup = a.backup or max(BACKUPS.glob("validering_*.json"))
    consensus = a.consensus or max(CONSENSUS_BACKUPS.glob("konsensus_*.json"), default=None)
    d = analyse(backup, consensus)
    summarise(d)
    if a.json:
        a.json.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        print(f"\n-> {a.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

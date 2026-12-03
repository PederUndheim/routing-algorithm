"""Which corridors a consensus meeting could settle without discussion, under
different rules - so the meetings can pick a rule before they start.

Reads only: a validation app backup (data/validation/backup/validering_*.json,
newest by default), the meetings and their corridor lists from
consensus_app/backend, and the corridor index for regions. From skimap/:

    python -m corridor_validation.consensus_rules
    python -m corridor_validation.consensus_rules --backup path/to/validering_X.json --json out.json

A rule has two halves:

  class rule   how far apart the experts' KAST verdicts may be. The 12-step
               scale is green -/0/+, blue -/0/+, red -/0/+, black -/0/+; a
               step is one notch, so blue + and red - are one step apart and
               blue - and blue + two. The spread is highest minus lowest step
               among the experts.
  flag rule    which ticks send a corridor to discussion anyway. Problematisk
               for publisering always does.

A corridor is judged on the experts who have rated it. With all three it is
"complete"; with two it is judged on those two (a forecast, the third may
still differ); with fewer it waits.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
BACKUPS = ROOT / "data" / "validation" / "backup"
INDEX = ROOT / "validation_app" / "frontend" / "public" / "corridors" / "index.json"

sys.path.insert(0, str(ROOT))
from consensus_app.backend.consensus import EXPERT_NAMES, IDS_FILE, MEETINGS  # noqa: E402

CLASSES = ("green", "blue", "red", "black")
LABEL = {"green": "Green", "blue": "Blue", "red": "Red", "black": "Black"}
SIGN = {-1: "−", 0: "0", 1: "+"}

Verdict = dict[str, Any]


def step(v: Verdict) -> int:
    """0 (green -) .. 11 (black +)."""
    return CLASSES.index(v["kast"]) * 3 + v.get("sub", 0) + 1


def spread(vs: list[Verdict]) -> int:
    s = [step(v) for v in vs]
    return max(s) - min(s)


def same_class(vs: list[Verdict]) -> bool:
    return len({v["kast"] for v in vs}) == 1


def majority_neighbour(vs: list[Verdict]) -> bool:
    """All in one class, or all but one in one class and that one in the
    class next to it. With two experts this is the same as "same class"."""
    if same_class(vs):
        return True
    if len(vs) < 3:
        return False
    idx = [CLASSES.index(v["kast"]) for v in vs]
    for c in set(idx):
        others = [i for i in idx if i != c]
        if len(others) == 1 and abs(others[0] - c) == 1:
            return True
    return False


# id, label, short explanation, test on the rated verdicts
CLASS_RULES: list[tuple[str, str, str, Callable[[list[Verdict]], bool]]] = [
    ("step0", "Same step", "all give exactly the same class and −/0/+",
     lambda vs: spread(vs) == 0),
    ("class", "Same class", "all the same main class, −/0/+ ignored",
     same_class),
    ("gap1", "Same class or ≤ 1 step", "also across a class line when all are within one step (e.g. blue + and red −)",
     lambda vs: same_class(vs) or spread(vs) <= 1),
    ("gap2", "Same class or ≤ 2 steps", "all within two steps, also across a class line",
     lambda vs: spread(vs) <= 2),
    ("majority", "Majority + neighbour", "two in one class, the third in the class next to it (any step) (the app)",
     majority_neighbour),
]

def _any(vs: list[Verdict], key: str) -> bool:
    return any(v.get(key) for v in vs)


def _size(vs: list[Verdict]) -> bool:
    return any(v.get("size", 0) != 0 for v in vs)


def _majority_doubt(vs: list[Verdict]) -> bool:
    """Usikker with a split class, from the majority: the lone one being
    unsure of a different class does not count. With no majority, any."""
    if same_class(vs):
        return False
    classes = [v["kast"] for v in vs]
    majority = next((k for k in classes if classes.count(k) * 2 > len(classes)), None)
    return any(v.get("doubt") and (majority is None or v["kast"] == majority) for v in vs)


# Test on all the rated verdicts of a corridor: True sends it to the meeting.
FLAG_RULES: list[tuple[str, str, Callable[[list[Verdict]], bool]]] = [
    ("strict", "Problematisk, Usikker and size",
     lambda vs: _any(vs, "problematic") or _any(vs, "doubt") or _size(vs)),
    ("doubt", "Problematisk and Usikker",
     lambda vs: _any(vs, "problematic") or _any(vs, "doubt")),
    ("split", "Problematisk, and Usikker only when the main classes differ",
     lambda vs: _any(vs, "problematic") or (_any(vs, "doubt") and not same_class(vs))),
    ("lone", "Problematisk, and Usikker only from the majority when the main classes differ (the app, 2026-11-20)",
     lambda vs: _any(vs, "problematic") or _majority_doubt(vs)),
    ("problem", "Only Problematisk",
     lambda vs: _any(vs, "problematic")),
]


def verdict_label(v: Verdict | None) -> str:
    if not v:
        return ""
    return f"{LABEL[v['kast']]} {SIGN[v.get('sub', 0)]}"


def auto_class(vs: list[Verdict]) -> str:
    """The middle step; with two experts, the harder of the two middles."""
    s = sorted(step(v) for v in vs)
    m = s[len(s) // 2]
    return CLASSES[m // 3]


def analyse(backup: Path) -> dict[str, Any]:
    dump = json.loads(backup.read_text(encoding="utf-8"))
    rated: dict[str, dict[int, Verdict]] = {}
    for v in dump["current"]:
        if v.get("kast"):
            rated.setdefault(v["user"], {})[int(v["corridor"])] = v
    regions = {c["id"]: c["region"] for c in json.loads(INDEX.read_text(encoding="utf-8"))}
    ids_of = json.loads(IDS_FILE.read_text(encoding="utf-8"))

    meetings = []
    for m in MEETINGS:
        if m.get("test"):
            continue
        experts = m["experts"]
        rows = []
        for cid in ids_of[m["id"]]:
            given = {e: rated.get(e, {}).get(cid) for e in experts}
            vs = [v for v in given.values() if v]
            row: dict[str, Any] = {
                "id": cid, "region": regions.get(cid, ""), "n": len(vs),
                "v": {e: (None if not v else {
                    "label": verdict_label(v), "kast": v["kast"], "step": step(v),
                    "problematic": bool(v.get("problematic")), "doubt": bool(v.get("doubt")),
                    "size": v.get("size", 0),
                }) for e, v in given.items()},
            }
            if len(vs) >= 2:
                row["spread"] = spread(vs)
                row["sameClass"] = same_class(vs)
                row["flags"] = {fid: test(vs) for fid, _, test in FLAG_RULES}
                row["classOk"] = {cid_: test(vs) for cid_, _, _, test in CLASS_RULES}
                row["auto"] = auto_class(vs)
            rows.append(row)
        meetings.append({"id": m["id"], "label": m["label"], "date": m["date"],
                         "experts": [{"id": e, "name": EXPERT_NAMES[e]} for e in experts],
                         "rows": rows})
    return {
        "backup": backup.name, "dumpedAt": dump.get("dumpedAt"),
        "classRules": [{"id": i, "label": l, "help": h} for i, l, h, _ in CLASS_RULES],
        "flagRules": [{"id": i, "label": l} for i, l, _ in FLAG_RULES],
        "meetings": meetings,
    }


def summarise(data: dict[str, Any]) -> None:
    for m in data["meetings"]:
        rows = m["rows"]
        full = [r for r in rows if r["n"] == 3]
        two = [r for r in rows if r["n"] == 2]
        print(f"\n== {m['label']} ({', '.join(e['name'] for e in m['experts'])}): "
              f"{len(rows)} corridors, {len(full)} rated by all three, {len(two)} by two, "
              f"{len(rows) - len(full) - len(two)} waiting")
        for scope, sel in (("all three", full), ("two or three", full + two)):
            print(f"  -- rated by {scope} ({len(sel)}): corridors to discuss")
            print("  " + " " * 32 + "".join(f"{f['id']:>10s}" for f in data["flagRules"]))
            for c in data["classRules"]:
                cells = []
                for f in data["flagRules"]:
                    disc = sum(1 for r in sel if not r["classOk"][c["id"]] or r["flags"][f["id"]])
                    cells.append(f"{disc:>10d}")
                print(f"  {c['label'][:32]:32s}" + "".join(cells))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backup", type=Path, help="default: newest in data/validation/backup")
    ap.add_argument("--json", type=Path, help="also write every corridor and rule as JSON here")
    a = ap.parse_args()
    backup = a.backup or max(BACKUPS.glob("validering_*.json"))
    data = analyse(backup)
    print(f"Backup: {backup.name}")
    summarise(data)
    if a.json:
        a.json.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        print(f"\n-> {a.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

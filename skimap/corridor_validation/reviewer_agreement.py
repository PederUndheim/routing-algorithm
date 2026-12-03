"""How much the validation reviewers agree on KAST class, with each other and
with the project's own final class (Peder's, from the corridor review).

Reads only: a validation app backup (data/validation/backup/validering_*.json,
newest by default) and the `colour` of corridors_final.gpkg. The test user is
left out. From skimap/:

    python -m corridor_validation.reviewer_agreement
    python -m corridor_validation.reviewer_agreement --backup path/to/validering_X.json

Per pair, on the corridors both have rated:
    n            corridors in common
    exact %      same class
    within1 %    at most one class apart
    kappa        Cohen's kappa, unweighted
    wkappa       Cohen's kappa, quadratic weights (classes are ordered)
    mean diff    row minus column in classes (+ = row rates harder)
Reviewer pairs also get mean |steps| (one -/0/+ notch is a step, a class three).
"""

from __future__ import annotations

import argparse
import itertools
import json
import sqlite3
from collections import Counter
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
BACKUPS = DATA / "validation" / "backup"
CORRIDORS = DATA / "corridors_final" / "corridors_final.gpkg"

CLASSES = ("green", "blue", "red", "black")
NAMES = {"havard": "Håvard", "finn": "Finn", "halvor": "Halvor", "markus": "Markus",
         "andreas": "Andreas"}
ME = "Peder"
TEST_USER = "test"


def load_reviewers(backup: Path) -> dict[str, dict[int, tuple[int, int]]]:
    """name -> corridor -> (class index, sub)."""
    dump = json.loads(backup.read_text(encoding="utf-8"))
    out: dict[str, dict[int, tuple[int, int]]] = {}
    for v in dump["current"]:
        if v["user"] == TEST_USER or not v.get("kast"):
            continue
        name = NAMES.get(v["user"], v["user"])
        out.setdefault(name, {})[int(v["corridor"])] = (CLASSES.index(v["kast"]), v.get("sub", 0))
    return dict(sorted(out.items()))


def load_mine() -> dict[int, tuple[int, int]]:
    con = sqlite3.connect(f"file:{CORRIDORS}?mode=ro", uri=True)
    try:
        return {int(cid): (CLASSES.index(colour), 0)
                for cid, colour in con.execute("select corridor_id, colour from corridors")}
    finally:
        con.close()


def kappa(a: list[int], b: list[int], weighted: bool) -> float:
    k = len(CLASSES)
    n = len(a)
    w = [[((i - j) ** 2 / (k - 1) ** 2) if weighted else float(i != j) for j in range(k)]
         for i in range(k)]
    obs = Counter(zip(a, b))
    ma, mb = Counter(a), Counter(b)
    po = sum(w[i][j] * c for (i, j), c in obs.items()) / n
    pe = sum(w[i][j] * ma[i] * mb[j] for i in range(k) for j in range(k)) / n ** 2
    return float("nan") if pe == 0 else 1 - po / pe


def pair_stats(x: dict[int, tuple[int, int]], y: dict[int, tuple[int, int]],
               steps: bool) -> dict[str, float] | None:
    common = sorted(x.keys() & y.keys())
    if not common:
        return None
    a = [x[c][0] for c in common]
    b = [y[c][0] for c in common]
    n = len(common)
    row = {"n": n,
           "exact %": 100 * sum(i == j for i, j in zip(a, b)) / n,
           "within1 %": 100 * sum(abs(i - j) <= 1 for i, j in zip(a, b)) / n,
           "kappa": kappa(a, b, False),
           "wkappa": kappa(a, b, True),
           "mean diff": sum(i - j for i, j in zip(a, b)) / n}
    if steps:
        row["mean |steps|"] = sum(abs((x[c][0] * 3 + x[c][1]) - (y[c][0] * 3 + y[c][1]))
                                  for c in common) / n
    return row


def table(rows: list[tuple[str, dict[str, float] | None]]) -> None:
    keys = ["n", "exact %", "within1 %", "kappa", "wkappa", "mean diff", "mean |steps|"]
    width = max(len(label) for label, _ in rows) + 2
    print("".ljust(width) + "".join(k.rjust(13) for k in keys))
    for label, r in rows:
        if r is None:
            print(label.ljust(width) + "no corridors in common".rjust(13))
            continue
        cells = []
        for k in keys:
            v = r.get(k)
            cells.append("" if v is None else f"{v:d}" if k == "n" else f"{v:.2f}")
        print(label.ljust(width) + "".join(c.rjust(13) for c in cells))


def confusion(x: dict[int, tuple[int, int]], y: dict[int, tuple[int, int]], name: str) -> None:
    common = x.keys() & y.keys()
    counts = Counter((x[c][0], y[c][0]) for c in common)
    print(f"\n{name} (rows) vs {ME} (columns), {len(common)} corridors:")
    print("".ljust(8) + "".join(c.rjust(8) for c in CLASSES))
    for i, ci in enumerate(CLASSES):
        print(ci.ljust(8) + "".join(str(counts[(i, j)]).rjust(8) for j in range(len(CLASSES))))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--backup", type=Path,
                        default=max(BACKUPS.glob("validering_*.json"), key=lambda p: p.name))
    args = parser.parse_args()

    reviewers = load_reviewers(args.backup)
    mine = load_mine()
    print(f"Backup: {args.backup.name}   ({ME}: {len(mine)} corridors in corridors_final)\n")

    print("Ratings per reviewer:")
    for name, r in reviewers.items():
        dist = Counter(cls for cls, _ in r.values())
        print(f"  {name:8s} {len(r):5d}   " + "  ".join(
            f"{c} {100 * dist[i] / len(r):4.1f}%" for i, c in enumerate(CLASSES)))
    dist = Counter(cls for cls, _ in mine.values())
    print(f"  {ME:8s} {len(mine):5d}   " + "  ".join(
        f"{c} {100 * dist[i] / len(mine):4.1f}%" for i, c in enumerate(CLASSES)))

    print(f"\nEach reviewer against {ME} (mean diff + = reviewer rates harder):")
    table([(name, pair_stats(r, mine, False)) for name, r in reviewers.items()])

    print("\nReviewer against reviewer (mean diff + = first rates harder):")
    table([(f"{a} vs {b}", pair_stats(reviewers[a], reviewers[b], True))
           for a, b in itertools.combinations(reviewers, 2)])

    # All reviewers pooled, so every rated corridor counts once per reviewer.
    pooled = {(name, c): v for name, r in reviewers.items() for c, v in r.items()}
    a = [v[0] for (_, c), v in pooled.items() if c in mine]
    b = [mine[c][0] for (_, c), v in pooled.items() if c in mine]
    print(f"\nAll reviewer ratings pooled against {ME}: n {len(a)}, "
          f"exact {100 * sum(i == j for i, j in zip(a, b)) / len(a):.1f}%, "
          f"wkappa {kappa(a, b, True):.2f}")

    multi = {}
    for name, r in reviewers.items():
        for c, (cls, _) in r.items():
            multi.setdefault(c, []).append(cls)
    multi = {c: v for c, v in multi.items() if len(v) >= 2}
    if multi:
        unanimous = sum(len(set(v)) == 1 for v in multi.values())
        majority = {}
        for c, v in multi.items():
            (top, cnt), *rest = Counter(v).most_common()
            if not rest or rest[0][1] < cnt:
                majority[c] = top
        agree_me = sum(majority[c] == mine[c][0] for c in majority if c in mine)
        print(f"Corridors rated by 2+ reviewers: {len(multi)}, unanimous on class: "
              f"{unanimous} ({100 * unanimous / len(multi):.1f}%); "
              f"with a clear majority: {len(majority)}, of which {ME} matches "
              f"{agree_me} ({100 * agree_me / max(1, len(majority)):.1f}%)")

    for name, r in reviewers.items():
        confusion(r, mine, name)


if __name__ == "__main__":
    main()

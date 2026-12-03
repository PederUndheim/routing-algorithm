"""What the adjustment pass reads, and never writes: the consensus, the experts'
verdicts, and the final corridor set.

- the consensus: the newest data/consensus/backup/konsensus_*.json
- the experts: the newest data/validation/backup/validering_*.json
- the meetings and their corridors: consensus_app/backend (meetings.json)
- corridor regions and bounds: validation_app/frontend/public/corridors/index.json
- which tours, model and width each corridor is made of: data/corridors_final/id_map.csv

Everything is read at startup. Take fresh backups of both apps (their
`admin backup`) and restart the server to see later changes.

The consensus as the meeting app shows it: a corridor is auto-classified by
the rule in corridor_validation/consensus_rules.py ("majority" + "lone"),
else it has the meeting's class. On an auto corridor that the meeting has
not given a width, the experts' width stands in, as in the meeting app.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from consensus_app.backend import consensus as meeting_defs
from corridor_validation import consensus_rules as rules
from skimap import paths

DATA = paths.DATA
CONSENSUS_BACKUPS = DATA / "consensus" / "backup"
VALIDATION_BACKUPS = DATA / "validation" / "backup"
FINAL = DATA / "corridors_final"
ID_MAP = FINAL / "id_map.csv"

CONSENSUS_TEXT = ("note", "midpointWhere", "endpointWhere", "otherWhat", "split1Where", "split2Where")
FOLLOW_UP = ("midpoint", "endpoint", "split", "other", "remove")


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def newest(folder: Path, pattern: str) -> Optional[Path]:
    found = sorted(folder.glob(pattern))
    return found[-1] if found else None


@dataclass
class Part:
    fid: int
    model: str
    width: str


@dataclass
class Corridor:
    id: int
    region: str
    bbox: list[float]
    length_m: int
    parts: list[Part] = field(default_factory=list)
    meeting: Optional[str] = None


@dataclass
class Inputs:
    corridors: dict[int, Corridor]
    meetings: list[dict[str, Any]]
    consensus: dict[int, dict[str, Any]]           # corridor -> the meeting's stored row
    experts: dict[int, dict[str, dict[str, Any]]]  # corridor -> expert id -> verdict
    sources: dict[str, Optional[str]]


def load() -> Inputs:
    root = _project_root()
    index_path = root / "validation_app" / "frontend" / "public" / "corridors" / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    corridors = {
        int(c["id"]): Corridor(id=int(c["id"]), region=c["region"], bbox=c["bbox"],
                               length_m=int(c.get("lengthM") or 0))
        for c in index
    }

    with ID_MAP.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if not row.get("corridor_id"):
                continue
            cid = int(row["corridor_id"])
            if cid in corridors:
                corridors[cid].parts.append(Part(fid=int(row["tour_fid"]), model=row["model"],
                                                 width=row["width"] or "standard"))

    meetings = [m for m in meeting_defs.meetings() if not m.get("test")]
    for m in meetings:
        for cid in m["corridors"]:
            if cid in corridors:
                corridors[cid].meeting = m["id"]
    meeting_ids = {m["id"] for m in meetings}

    consensus: dict[int, dict[str, Any]] = {}
    cons_file = newest(CONSENSUS_BACKUPS, "konsensus_*.json")
    if cons_file:
        for row in json.loads(cons_file.read_text(encoding="utf-8"))["current"]:
            if row.get("meeting") in meeting_ids:
                consensus[int(row["corridor"])] = row

    experts: dict[int, dict[str, dict[str, Any]]] = {}
    val_file = newest(VALIDATION_BACKUPS, "validering_*.json")
    if val_file:
        for row in json.loads(val_file.read_text(encoding="utf-8"))["current"]:
            experts.setdefault(int(row["corridor"]), {})[row["user"]] = row

    return Inputs(corridors=corridors, meetings=meetings, consensus=consensus, experts=experts,
                  sources={"consensus": cons_file.name if cons_file else None,
                           "validation": val_file.name if val_file else None})


# --- the consensus, as the meeting app shows it --------------------------------

def meeting_experts(inputs: Inputs, corridor: Corridor) -> list[str]:
    meeting = next((m for m in inputs.meetings if m["id"] == corridor.meeting), None)
    return [e["id"] for e in meeting["experts"]] if meeting else []


def rated(inputs: Inputs, corridor: Corridor) -> list[dict[str, Any]]:
    by = inputs.experts.get(corridor.id, {})
    return [by[e] for e in meeting_experts(inputs, corridor) if by.get(e, {}).get("kast")]


def auto_step(inputs: Inputs, corridor: Corridor) -> Optional[tuple[str, int]]:
    """(class, sub) when the rule settles the corridor before the meeting."""
    experts = meeting_experts(inputs, corridor)
    vs = rated(inputs, corridor)
    if not experts or len(vs) < len(experts):
        return None
    if not rules.majority_neighbour(vs) or rules._any(vs, "problematic") or rules._majority_doubt(vs):
        return None
    steps = sorted(rules.step(v) for v in vs)
    middle = steps[len(steps) // 2]
    return rules.CLASSES[middle // 3], middle % 3 - 1


def effective(inputs: Inputs, corridor: Corridor) -> dict[str, Any]:
    """What the consensus says about this corridor's shape, for the page."""
    row = inputs.consensus.get(corridor.id) or {}
    auto = auto_step(inputs, corridor)
    reopened = bool(auto and row.get("reopened"))
    if auto and not reopened:
        # A change made in the meeting stores the auto class along with it.
        kast, sub = (row["kast"], int(row.get("sub") or 0)) if row.get("kast") else auto
        how = "auto"
    elif row.get("kast"):
        kast, sub, how = row["kast"], int(row.get("sub") or 0), "møtet"
    else:
        kast, sub, how = None, 0, "ikke avklart" if corridor.meeting else "ingen møte"

    size, size_from = 0, None
    if row.get("sizeSet"):
        size = int(row.get("size") or 0)
        size_from = "gjennomgang av auto" if row.get("sizeReview") else "møtet"
    elif how == "auto":
        smaller, bigger = expert_size(inputs, corridor)
        if smaller or bigger:
            size = 0 if (smaller and bigger) else (-1 if smaller else 1)
            size_from = "ekspert (" + ", ".join(smaller + bigger) + ")"
            if smaller and bigger:
                size_from = "eksperter uenige (mindre: " + ", ".join(smaller) + "; større: " + ", ".join(bigger) + ")"

    follow = {k: bool(row.get(k)) for k in FOLLOW_UP}
    texts = {k: str(row.get(k) or "").strip() for k in CONSENSUS_TEXT}
    return {
        "kast": kast, "sub": sub, "how": how, "reopened": reopened,
        "size": size, "sizeFrom": size_from,
        "sizeSplit": size_from is not None and size_from.startswith("eksperter uenige"),
        **follow, **texts,
        "split1Kast": row.get("split1Kast"), "split1Sub": int(row.get("split1Sub") or 0),
        "split2Kast": row.get("split2Kast"), "split2Sub": int(row.get("split2Sub") or 0),
    }


def expert_size(inputs: Inputs, corridor: Corridor) -> tuple[list[str], list[str]]:
    by = inputs.experts.get(corridor.id, {})
    names = meeting_defs.EXPERT_NAMES
    smaller = [names[e] for e in meeting_experts(inputs, corridor) if by.get(e, {}).get("kast") and by[e].get("size") == -1]
    bigger = [names[e] for e in meeting_experts(inputs, corridor) if by.get(e, {}).get("kast") and by[e].get("size") == 1]
    return smaller, bigger


def work_kind(eff: dict[str, Any], inputs: Inputs, corridor: Corridor) -> Optional[str]:
    """Why the corridor is in the work list: "konsensus" when the consensus
    asks for a width or follow-up work or has a comment, "ekspert" when only an
    expert's note does, else None."""
    if eff["size"] != 0 or eff["sizeSplit"] or any(eff[k] for k in FOLLOW_UP) or any(eff[k] for k in CONSENSUS_TEXT):
        return "konsensus"
    by = inputs.experts.get(corridor.id, {})
    if any(str(by.get(e, {}).get("note") or "").strip() for e in meeting_experts(inputs, corridor)):
        return "ekspert"
    return None


def expert_cards(inputs: Inputs, corridor: Corridor) -> list[dict[str, Any]]:
    by = inputs.experts.get(corridor.id, {})
    out = []
    for e in meeting_experts(inputs, corridor):
        v = by.get(e) or {}
        out.append({"id": e, "name": meeting_defs.EXPERT_NAMES[e], "kast": v.get("kast"),
                    "sub": int(v.get("sub") or 0), "size": int(v.get("size") or 0),
                    "note": str(v.get("note") or ""), "doubt": bool(v.get("doubt")),
                    "problematic": bool(v.get("problematic"))})
    return out

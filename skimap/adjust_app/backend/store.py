"""What has been decided and done for each corridor, on disk as JSON:
data/adjust/adjust.json.

One row per corridor and every change before it in `history`, written through
at once via a temporary file (os.replace is atomic on Windows too), as the
corridor review's review.json is. Nothing else writes here, and this writes
nothing else.

A row:

    noChange    the corridor needs nothing ("Ingen endring")
    width       the width for the final routing, as slack in percent
                (standard 20), or None to keep what it has
    model       the model for the final routing, or None to keep it
    kast / sub  the corridor's class when it is not the consensus's (None:
                the consensus's stands)
    midpoint / endpoint / trim / split / remove / other
                fixed in ArcGIS (True) - each but remove with the new tour ids
                it got (midpointTours ...), and other with what was done
    split1Tours / split2Tours
                a split's two new tours: the ids of each, in the consensus's
                order (tour 1, tour 2)
    split1Kast / split1Sub, split2Kast / split2Sub
                each new tour's class when it is not the consensus's
                (None: the consensus's split class stands)
    note        free text
    legs        round 2: per tour id ("847"), the model and width that leg
                is built with when not the corridor's - {"model", "width"},
                either None
    legsDone    round 2: the legs of a re-routed or split corridor are
                looked at and settled
    legsSeen    written by the server with legsDone: each leg's start and end
                then ({"847": [sx, sy, ex, ey]}), so a tour edited in ArcGIS
                afterwards brings the corridor back to be checked

A corridor is done when it has noChange, a width, a model, a class, or
anything fixed.
"""

from __future__ import annotations

import json
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from skimap import paths

PATH = paths.DATA / "adjust" / "adjust.json"

EDITS = ("midpoint", "endpoint", "trim", "split", "remove", "other")
TOURS = ("midpointTours", "endpointTours", "trimTours", "split1Tours", "split2Tours", "otherTours")
KASTS = ("green", "blue", "red", "black")
CLASS_KAST = ("kast", "split1Kast", "split2Kast")
CLASS_SUB = ("sub", "split1Sub", "split2Sub")
TEXTS = (*TOURS, "otherWhat", "note")
TEXT_MAX = 4000

DEFAULT: dict[str, Any] = {
    "noChange": False, "width": None, "model": None,
    **{e: False for e in EDITS}, **{t: "" for t in TEXTS},
    **{k: None for k in CLASS_KAST}, **{k: 0 for k in CLASS_SUB},
    "legs": {}, "legsDone": False, "legsSeen": {},
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# The first version (2026-11-23 morning) named widths and kept a plan: a
# status, and tasks still to do. Only its widths and models carry over - its
# tasks were plans, not fixes, and none had been set.
OLD_WIDTHS = {"very_narrow": 5.0, "narrow": 10.0, "standard": 20.0, "wide": 30.0}


def _upgrade(row: dict[str, Any]) -> dict[str, Any]:
    out = {**DEFAULT, **{k: v for k, v in row.items() if k in DEFAULT or k == "updatedAt"}}
    if isinstance(out["width"], str):
        out["width"] = OLD_WIDTHS.get(out["width"])
    # Before 2026-11-23 afternoon a split had one field for both tours.
    if str(row.get("splitTours") or "").strip() and not out["split1Tours"]:
        out["split1Tours"] = row["splitTours"]
    if "status" in row:
        out["noChange"] = row["status"] == "none"
        for e in EDITS:
            out[e] = False
    return out


def done(row: Optional[dict[str, Any]]) -> bool:
    return bool(row) and bool(row.get("noChange") or row.get("width") is not None or row.get("model")
                              or row.get("kast") or any(row.get(e) for e in EDITS))


class Store:
    def __init__(self, path: Optional[Path] = None, *, widths: Iterable[float] = (),
                 models: Iterable[str] = ()):
        self.path = Path(path) if path else PATH
        self.widths = set(widths)
        self.models = set(models)
        self.rows: dict[int, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        if self.path.is_file():
            body = json.loads(self.path.read_text(encoding="utf-8-sig"))
            self.rows = {int(k): _upgrade(v) for k, v in (body.get("rows") or {}).items()}
            self.history = list(body.get("history") or [])

    def get(self, cid: int) -> Optional[dict[str, Any]]:
        return self.rows.get(int(cid))

    def validate(self, patch: Any) -> dict[str, Any]:
        if not isinstance(patch, dict) or not patch:
            raise ValueError("tom endring")
        out: dict[str, Any] = {}
        for key, value in patch.items():
            if key == "width":
                if value is not None:
                    if isinstance(value, bool) or not isinstance(value, (int, float)):
                        raise ValueError("bredde må være et tall")
                    value = float(value)
                    if self.widths and value not in self.widths:
                        raise ValueError(f"ukjent bredde {value:g}")
            elif key == "model":
                if value is not None and self.models and value not in self.models:
                    raise ValueError(f"ukjent modell {value!r}")
            elif key in CLASS_KAST:
                if value is not None and value not in KASTS:
                    raise ValueError(f"ukjent klasse {value!r}")
            elif key in CLASS_SUB:
                if isinstance(value, bool) or value not in (-1, 0, 1):
                    raise ValueError(f"{key} må være -1, 0 eller 1")
            elif key == "legs":
                value = self._legs(value)
            elif key == "legsSeen":
                if not isinstance(value, dict) or not all(
                        str(k).isdigit() and isinstance(v, list) and len(v) == 4
                        and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)
                        for k, v in value.items()):
                    raise ValueError("legsSeen må være start og slutt per tur")
            elif key in ("noChange", "legsDone") or key in EDITS:
                if not isinstance(value, bool):
                    raise ValueError(f"{key} må være sann/usann")
            elif key in TEXTS:
                if not isinstance(value, str) or len(value) > TEXT_MAX:
                    raise ValueError(f"{key} må være tekst")
            else:
                raise ValueError(f"ukjent felt {key!r}")
            out[key] = value
        return out

    def _legs(self, value: Any) -> dict[str, dict[str, Any]]:
        if not isinstance(value, dict) or len(value) > 50:
            raise ValueError("legs må være et oppslag per tur")
        out = {}
        for fid, choice in value.items():
            if not str(fid).isdigit() or not isinstance(choice, dict) or set(choice) - {"model", "width"}:
                raise ValueError(f"ugyldig legg {fid!r}")
            model, width = choice.get("model"), choice.get("width")
            if model is not None and self.models and model not in self.models:
                raise ValueError(f"ukjent modell {model!r}")
            if width is not None:
                if isinstance(width, bool) or not isinstance(width, (int, float)):
                    raise ValueError("bredde må være et tall")
                width = float(width)
                if self.widths and width not in self.widths:
                    raise ValueError(f"ukjent bredde {width:g}")
            if model is not None or width is not None:
                out[str(int(fid))] = {"model": model, "width": width}
        return out

    def update(self, cid: int, patch: dict[str, Any]) -> dict[str, Any]:
        patch = self.validate(patch)
        with self.lock:
            row = {**DEFAULT, **(self.rows.get(cid) or {}), **patch, "updatedAt": _now()}
            self.rows[cid] = row
            self.history.append({"corridor": cid, "at": row["updatedAt"], "patch": patch})
            self._save()
            return row

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = {"updated": _now(),
                "rows": {str(k): v for k, v in sorted(self.rows.items())},
                "history": self.history}
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent,
                                         prefix=self.path.name, suffix=".tmp", delete=False) as handle:
            handle.write(json.dumps(body, indent=1, ensure_ascii=False))
            temporary = Path(handle.name)
        # Windows refuses the replace while another process has adjust.json
        # open (route_own reads it during Rut på nytt): wait a little and retry
        # rather than lose the save (crashed the server 2026-12-02).
        for attempt in range(20):
            try:
                temporary.replace(self.path)
                return
            except PermissionError:
                if attempt == 19:
                    temporary.unlink(missing_ok=True)
                    raise
                time.sleep(0.25)

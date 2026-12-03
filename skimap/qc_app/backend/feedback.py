"""The users, the corridors, and what a user can say about a corridor.

## Users

No passwords beyond the app's shared access code: everyone sees every user,
picks their own name, and everything they do is stored under that user. A
new user gives a name and picks the regions they want to look at (one or
more, changeable later). The id is made from the name once and never
changes, since feedback is stored under it.

There is no test user any more (removed 2026-12-03, before the app was
opened to people). Its id `test` stays reserved: it is never listed, never
given to a new user, and anything stored under it is left out of the export.

## Feedback on a corridor

    kast   green | blue | red | black, or None: the main class the corridor
           should have, when the user thinks the map's is wrong. Never the
           map's own class.
    note   a comment on the class or anything else

A corridor with either one set counts as having feedback. Nothing is stored
for corridors only looked at.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

CORRIDORS_FILE = Path(__file__).resolve().parent / "corridors.json"

KAST_CLASSES = ("green", "blue", "red", "black")
TEXT_MAX = 4000
NAME_MAX = 60
RETIRED_IDS = frozenset({"test"})     # the old test user: never listed or exported
FIELDS = ("kast", "note")
DEFAULT: dict[str, Any] = {"kast": None, "note": ""}


class Corridors:
    """The map as prepare.py left it: each corridor's class and the regions."""

    def __init__(self, path: Path = CORRIDORS_FILE) -> None:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.classes: dict[int, str] = {int(k): v for k, v in data.get("classes", {}).items()}
        self.regions: list[str] = data.get("regions", [])


def normal_name(name: str) -> str:
    """A name as compared for 'taken': case, spacing and accents as typed aside."""
    return " ".join(unicodedata.normalize("NFC", name).split()).casefold()


def clean_name(name: Any) -> str:
    if not isinstance(name, str):
        raise ValueError("name must be text")
    name = " ".join(unicodedata.normalize("NFC", name).split())
    if not name:
        raise ValueError("Skriv inn et navn")
    if len(name) > NAME_MAX:
        raise ValueError(f"Navnet kan være høyst {NAME_MAX} tegn")
    return name


def make_id(name: str, taken: set[str]) -> str:
    """A short ascii id from the name, unique among `taken`."""
    ascii_name = unicodedata.normalize("NFKD", name.replace("ø", "o").replace("Ø", "o")
                                       .replace("æ", "ae").replace("Æ", "ae"))
    base = re.sub(r"[^a-z0-9]+", "-", ascii_name.encode("ascii", "ignore").decode().lower()).strip("-")[:30] or "bruker"
    candidate, n = base, 2
    while candidate in taken or candidate in RETIRED_IDS:
        candidate, n = f"{base}-{n}", n + 1
    return candidate


def clean_regions(regions: Any, known: list[str]) -> list[str]:
    if not isinstance(regions, list) or not all(isinstance(r, str) for r in regions):
        raise ValueError("regions must be a list of region names")
    unknown = [r for r in regions if r not in known]
    if unknown:
        raise ValueError(f"unknown region {unknown[0]!r}")
    if not regions:
        raise ValueError("Velg minst én region")
    return [r for r in known if r in set(regions)]   # map order, no repeats


def validate_patch(patch: Any, corridor: int, corridors: Corridors) -> dict[str, Any]:
    """`patch` checked, or ValueError naming what is wrong."""
    if not isinstance(patch, dict) or not patch:
        raise ValueError("patch must be a non-empty object")
    clean: dict[str, Any] = {}
    for key, value in patch.items():
        if key == "kast":
            if value is not None and value not in KAST_CLASSES:
                raise ValueError(f"kast must be one of {KAST_CLASSES} or null")
            if value is not None and value == corridors.classes.get(corridor):
                raise ValueError("Korridoren har allerede denne klassen")
        elif key == "note":
            if not isinstance(value, str) or len(value) > TEXT_MAX:
                raise ValueError(f"note must be text of at most {TEXT_MAX} characters")
        else:
            raise ValueError(f"unknown field {key!r}")
        clean[key] = value
    return clean


def complete(row: dict[str, Any]) -> dict[str, Any]:
    """A stored row with defaults for the fields it never had."""
    return {**DEFAULT, **{k: v for k, v in row.items() if k in DEFAULT or k == "updatedAt"}}

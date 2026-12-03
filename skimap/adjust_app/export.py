r"""What was decided and done per corridor, as a spreadsheet.

    & "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat" -m adjust_app.export
        -> data/adjust/export/justering_<time>.xlsx

Sheets:
    Korridorer  every corridor done: its class (the consensus's and any new
                one), width and model for the final routing,
                what was fixed in ArcGIS and the new tour ids, what the
                consensus said
    ArcGIS      one row per fix: the corridor, its tours now, the new tour ids -
                what has to be re-routed; a split gives a row per new tour,
                with its class
    Bredde      per tour with a new width or model: from what to what

Reads data/adjust/adjust.json and the same inputs as the server; writes nothing else.
"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from skimap import paths

from .backend import inputs as inputs_module
from .backend.store import Store

OUT = paths.DATA / "adjust" / "export"

EDITS = [("midpoint", "midpointTours", "Nytt mellompunkt"), ("endpoint", "endpointTours", "Endre start/slutt"),
         ("trim", "trimTours", "Fjern variant/del"), ("split", None, "Del i to turer"),
         ("other", "otherTours", "Annet"), ("remove", None, "Slett korridor")]


def _pct(value) -> str:
    return "" if value is None else f"{float(value):g} %".replace(".", ",")


KAST_LABEL = {"green": "Grønn", "blue": "Blå", "red": "Rød", "black": "Svart"}


def _class(kast, sub) -> str:
    return KAST_LABEL[kast] + {-1: " −", 0: "", 1: " +"}[int(sub or 0)] if kast else ""


def split_tour(row: dict[str, Any], eff: dict[str, Any], n: int) -> tuple[str, str, str, str]:
    """A split's tour n: where it goes (consensus), its class and where that
    came from, and its new tour ids."""
    if row.get(f"split{n}Kast"):
        kast, sub, source = row[f"split{n}Kast"], row.get(f"split{n}Sub"), "satt her"
    elif eff.get(f"split{n}Kast"):
        kast, sub, source = eff[f"split{n}Kast"], eff.get(f"split{n}Sub"), "konsensus"
    else:
        kast, sub, source = None, 0, ""
    return eff.get(f"split{n}Where", ""), _class(kast, sub), source, str(row.get(f"split{n}Tours") or "").strip()


def _fixed(row: dict[str, Any], eff: dict[str, Any]) -> list[tuple[str, str]]:
    out = []
    for flag, tours, label in EDITS:
        if not row.get(flag):
            continue
        if flag == "split":
            for n in (1, 2):
                where, klass, source, ids = split_tour(row, eff, n)
                klass += " (satt her)" if klass and source == "satt her" else ""
                about = ", ".join(t for t in (where, klass) if t)
                out.append((f"{label} – tur {n}" + (f" ({about})" if about else ""), ids))
            continue
        what = label + (f" ({row['otherWhat'].strip()})" if flag == "other" and row.get("otherWhat", "").strip() else "")
        out.append((what, str(row.get(tours) or "").strip() if tours else ""))
    return out


def _consensus_text(eff: dict[str, Any]) -> str:
    parts = []
    if eff["size"] or eff["sizeSplit"]:
        size = "mindre/større" if eff["sizeSplit"] else ("mindre" if eff["size"] < 0 else "større")
        parts.append(f"{size} korridor" + (f" ({eff['sizeFrom']})" if eff["sizeFrom"] and eff["sizeFrom"] != "møtet" else ""))
    for key, label in (("midpoint", "mellompunkt"), ("endpoint", "sluttpunkt"), ("split", "to turer"),
                       ("other", "annet"), ("remove", "slett")):
        if eff[key]:
            where = {"midpoint": eff["midpointWhere"], "endpoint": eff["endpointWhere"], "other": eff["otherWhat"],
                     "split": " / ".join(t for t in (eff["split1Where"], eff["split2Where"]) if t)}.get(key, "")
            parts.append(f"{label}: {where}" if where else label)
    if eff["note"]:
        parts.append(eff["note"])
    return "\n".join(parts)


def build(store_path: Optional[Path] = None) -> Workbook:
    from .backend.corridors import NAME_PCT
    from .backend.store import done

    inputs = inputs_module.load()
    store = Store(store_path)
    meeting_label = {m["id"]: m["label"] for m in inputs.meetings}

    book = Workbook()
    main_sheet = book.active
    main_sheet.title = "Korridorer"
    main_sheet.append(["Korridor", "Region", "Møte", "Ingen endring", "Klasse (konsensus)", "Ny klasse",
                       "Turer nå (fid)", "Modell nå", "Bredde nå", "Ny bredde", "Ny modell", "Fikset i ArcGIS", "Nye tur-ID-er", "Notat",
                       "Konsensus om formen", "Endret"])
    arcgis = book.create_sheet("ArcGIS")
    arcgis.append(["Korridor", "Region", "Turer nå (fid)", "Fikset", "Nye tur-ID-er", "Ny bredde", "Ny modell", "Notat"])
    widths = book.create_sheet("Bredde")
    widths.append(["Korridor", "Tur (fid)", "Del", "Modell nå", "Bredde nå", "Modell", "Bredde"])

    for cid, row in sorted(store.rows.items()):
        corridor = inputs.corridors.get(cid)
        if corridor is None or not done(row):
            continue
        eff = inputs_module.effective(inputs, corridor)
        fids = ", ".join(str(p.fid) for p in corridor.parts)
        fixed = _fixed(row, eff)
        main_sheet.append([
            cid, corridor.region, meeting_label.get(corridor.meeting or "", ""), "ja" if row.get("noChange") else "",
            _class(eff["kast"], eff["sub"]), _class(row.get("kast"), row.get("sub")), fids, ", ".join(p.model for p in corridor.parts),
            ", ".join(_pct(NAME_PCT.get(p.width)) for p in corridor.parts),
            _pct(row.get("width")), row.get("model") or "",
            "\n".join(what for what, _ in fixed), "\n".join(ids for _, ids in fixed if ids),
            row.get("note", ""), _consensus_text(eff), (row.get("updatedAt") or "")[:16].replace("T", " "),
        ])
        for what, ids in fixed:
            arcgis.append([cid, corridor.region, fids, what, ids, _pct(row.get("width")), row.get("model") or "",
                           row.get("note", "")])
        if row.get("width") is not None or row.get("model"):
            for i, p in enumerate(corridor.parts, 1):
                now = NAME_PCT.get(p.width)
                widths.append([cid, p.fid, f"{i}/{len(corridor.parts)}", p.model, _pct(now),
                               row.get("model") or p.model, _pct(row.get("width") if row.get("width") is not None else now)])

    for sheet in book.worksheets:
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        sheet.freeze_panes = "A2"
        for column in sheet.columns:
            longest = max(len(str(c.value or "").split("\n")[0]) for c in column)
            sheet.column_dimensions[column[0].column_letter].width = min(60, max(9, longest + 2))
            for c in column[1:]:
                c.alignment = Alignment(wrap_text=True, vertical="top")
    return book


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="adjust_app.export")
    parser.add_argument("--store", type=Path, help="another adjust.json")
    args = parser.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"justering_{datetime.now():%Y%m%d_%H%M}.xlsx"
    build(args.store).save(path)
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

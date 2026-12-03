r"""Results out: the admin side of the quality check app.

    $py = "C:\Program Files\QGIS 4.2.0\bin\python-qgis.bat"
    & $py -m qc_app.admin export      # -> data/qc/export/kvalitet_<time>.xlsx
    & $py -m qc_app.admin backup      # -> data/qc/backup/kvalitet_<time>.json

Each talks to the API: --api (default: QC_API, else localhost) with --key
(default: QC_ADMIN_KEY, else "dev", the local server's key).

## The export

"Tilbakemeldinger": one row per user per corridor with feedback, in corridor
order - the corridor, its class on the map, the class the user says it should
have, and the comment. "Per korridor": one row per corridor with any
feedback, how many gave it and the classes asked for. "Brukere": every user,
their regions and how many corridors they gave feedback on. The test user is
never in it. A last sheet holds every write ever made, oldest first.

The class on the map is this build's (frontend/public/corridors/index.json);
after a new prepare it is the new one.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .backend.feedback import TEST_USER

HERE = Path(__file__).resolve().parent
INDEX = HERE / "frontend" / "public" / "corridors" / "index.json"
OUT = HERE.parent / "data" / "qc"

CLASS_NO = {"green": "Enkelt (1)", "blue": "Utfordrende (2)", "red": "Komplekst (3)", "black": "Ekstremt (4)"}


def _call(args: argparse.Namespace, path: str) -> Any:
    request = Request(args.api.rstrip("/") + path, headers={"X-Admin-Key": args.key})
    try:
        with urlopen(request, timeout=120) as response:
            return json.loads(response.read())
    except HTTPError as e:
        raise SystemExit(f"GET {path}: {e.code} {e.read().decode(errors='replace')}")


def export(args: argparse.Namespace) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    dump = _call(args, "/api/admin/dump")
    index = {c["id"]: c for c in json.loads(INDEX.read_text(encoding="utf-8"))["corridors"]}
    users = {u["id"]: u for u in dump["users"] if u["id"] != TEST_USER["id"]}
    rows = sorted((r for r in dump["current"]
                   if r["userId"] in users and (r.get("kast") or str(r.get("note") or "").strip())),
                  key=lambda r: (r["corridor"], users[r["userId"]]["name"]))

    def finish(sheet, header: list[str], wide: tuple[str, ...]) -> None:
        for cell in sheet[1]:
            cell.font = Font(bold=True)
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = sheet.dimensions
        for i, title in enumerate(header, 1):
            sheet.column_dimensions[get_column_letter(i)].width = 50 if title in wide else max(8, min(len(title) + 4, 22))

    book = Workbook()
    sheet = book.active
    sheet.title = "Tilbakemeldinger"
    header = ["ID", "Region", "Klasse i kartet", "Foreslått klasse", "Kommentar", "Bruker", "Sist endret"]
    sheet.append(header)
    for r in rows:
        c = index.get(r["corridor"], {"region": "", "kast": None})
        sheet.append([r["corridor"], c["region"], CLASS_NO.get(c["kast"], ""), CLASS_NO.get(r.get("kast") or "", ""),
                      str(r.get("note") or "").strip(), users[r["userId"]]["name"], r.get("updatedAt", "")])
    finish(sheet, header, ("Kommentar",))

    per = book.create_sheet("Per korridor")
    header = ["ID", "Region", "Klasse i kartet", "Antall", "Foreslått klasse (antall)", "Kommentarer"]
    per.append(header)
    by_corridor: dict[int, list[dict]] = {}
    for r in rows:
        by_corridor.setdefault(r["corridor"], []).append(r)
    for cid, rs in sorted(by_corridor.items()):
        c = index.get(cid, {"region": "", "kast": None})
        asked = Counter(CLASS_NO[r["kast"]] for r in rs if r.get("kast"))
        notes = " | ".join(f"{users[r['userId']]['name']}: {str(r['note']).strip()}" for r in rs if str(r.get("note") or "").strip())
        per.append([cid, c["region"], CLASS_NO.get(c["kast"], ""), len(rs),
                    ", ".join(f"{k} ({n})" for k, n in asked.most_common()), notes])
    finish(per, header, ("Kommentarer",))

    people = book.create_sheet("Brukere")
    header = ["Navn", "Regioner", "Korridorer med tilbakemelding", "Laget"]
    people.append(header)
    given = Counter(r["userId"] for r in rows)
    for u in users.values():
        people.append([u["name"], ", ".join(u["regions"]), given[u["id"]], u["createdAt"]])
    finish(people, header, ("Regioner",))

    log = book.create_sheet("Historikk")
    log.append(["Tid (server)", "Tid (klient)", "Bruker", "ID", "Endring"])
    for h in dump["history"]:
        if h["userId"] in users:
            log.append([h["serverTs"], h["clientTs"], users[h["userId"]]["name"], h["corridor"],
                        json.dumps(h["patch"], ensure_ascii=False)])
    for cell in log[1]:
        cell.font = Font(bold=True)

    out = Path(args.out) if args.out else OUT / "export" / f"kvalitet_{datetime.now():%Y%m%d_%H%M}.xlsx"
    out.parent.mkdir(parents=True, exist_ok=True)
    book.save(out)
    print(f"{len(users)} users, {len(rows)} feedback rows on {len(by_corridor)} corridors -> {out}")


def backup(args: argparse.Namespace) -> None:
    dump = _call(args, "/api/admin/dump")
    out = Path(args.out) if args.out else OUT / "backup" / f"kvalitet_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dump, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(dump['users'])} users, {len(dump['current'])} rows, {len(dump['history'])} history rows -> {out}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m qc_app.admin", description=__doc__.split("\n\n")[0])
    parser.add_argument("--api", default=os.environ.get("QC_API", "http://127.0.0.1:8795"))
    parser.add_argument("--key", default=os.environ.get("QC_ADMIN_KEY", "dev"))
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("export", help="the spreadsheet")
    p.add_argument("--out")
    p.set_defaults(func=export)
    p = sub.add_parser("backup", help="everything in the store, as JSON")
    p.add_argument("--out")
    p.set_defaults(func=backup)
    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())

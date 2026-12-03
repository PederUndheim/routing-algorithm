"""Rut på nytt from the page: adjust_app/scripts/route_all.sh as a background
process of the API, one run at a time.

The same as running the script in Git Bash: only tours new or moved in
tours.gpkg route again (all models resume), then the plan, the road models
for their corridors, the wide bands, the merge and the final set. Output goes
to data/adjust/ruting/logs/route_all.log; the step shown is the last line of
progress.log, which every step writes to.
"""

from __future__ import annotations

import shutil
import subprocess
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from skimap import paths

ROOT = paths.DATA.parent
SCRIPT = "adjust_app/scripts/route_all.sh"
LOG = paths.DATA / "adjust" / "ruting" / "logs"
# Git Bash; not WSL's bash in System32, which would not find /c/... paths.
BASHES = (Path(r"C:\Program Files\Git\bin\bash.exe"), Path(r"C:\Program Files\Git\usr\bin\bash.exe"))


def _bash() -> str:
    for path in BASHES:
        if path.is_file():
            return str(path)
    found = shutil.which("bash")
    if found and "system32" not in found.lower():
        return found
    raise ValueError("fant ikke Git Bash - kjør adjust_app/scripts/route_all.sh selv")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Reroute:
    """The one run: start() it, status() while it goes; on_done runs when it
    has ended (the server reads the routes again there)."""

    def __init__(self, on_done: Callable[[], Any]):
        self.on_done = on_done
        self.lock = threading.Lock()
        self.process: Optional[subprocess.Popen] = None
        self.started: Optional[str] = None
        self.finished: Optional[str] = None
        self.rc: Optional[int] = None
        self.error: Optional[str] = None

    def running(self) -> bool:
        return self.process is not None and self.finished is None

    def start(self) -> dict[str, Any]:
        with self.lock:
            if self.running():
                raise ValueError("rutingen går allerede")
            LOG.mkdir(parents=True, exist_ok=True)
            with open(LOG / "progress.log", "a", encoding="utf-8") as p:
                p.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} ROUTE_ALL fra appen\n")
            out = open(LOG / "route_all.log", "w", encoding="utf-8")
            self.process = subprocess.Popen([_bash(), SCRIPT], cwd=ROOT, stdout=out,
                                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            self.started, self.finished, self.rc, self.error = _now(), None, None, None
            threading.Thread(target=self._wait, args=(self.process, out), daemon=True).start()
        return self.status()

    def _wait(self, process: subprocess.Popen, out) -> None:
        rc = process.wait()
        out.close()
        try:
            self.on_done()
        except Exception as problem:  # noqa: BLE001 - shown in the page
            self.error = f"ruting ferdig, men innlesingen feilet: {problem}"
        self.rc, self.finished = rc, _now()

    def status(self) -> dict[str, Any]:
        return {"running": self.running(), "started": self.started, "finished": self.finished,
                "rc": self.rc, "error": self.error, "step": _last_step()}


def _last_step() -> Optional[str]:
    """The newest line of progress.log, without its date."""
    path = LOG / "progress.log"
    if not path.is_file():
        return None
    with open(path, "rb") as handle:
        handle.seek(0, 2)
        handle.seek(max(0, handle.tell() - 2000))
        lines = handle.read().decode("utf-8", "replace").strip().splitlines()
    return lines[-1][11:] if lines else None

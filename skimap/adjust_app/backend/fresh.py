"""Fresh consensus and validation, straight from the live apps.

The adjustment reads the newest backup of each (inputs.py). This takes a new
one from each live API - the same `admin backup` as the apps' own admin
scripts, called here - so a click in the page brings the numbers up to date
with the meetings. It only reads from the live apps and writes the backups
where `admin backup` writes them (data/consensus/backup, data/validation/backup).

Needs four settings, as Windows user environment variables (never in the repo):

    CONSENSUS_API         the consensus API's address
    CONSENSUS_ADMIN_KEY   its admin key
    VALIDATION_API        the validation API's address
    VALIDATION_ADMIN_KEY  its admin key

Read at the click, from the process environment or else the user's saved
variables (setx), so setting them needs no restart.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
from typing import Any, Optional

SETTINGS = ("CONSENSUS_API", "CONSENSUS_ADMIN_KEY", "VALIDATION_API", "VALIDATION_ADMIN_KEY")


def setting(name: str) -> Optional[str]:
    value = os.environ.get(name)
    if value:
        return value
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, _ = winreg.QueryValueEx(key, name)
            return str(value) or None
    except (ImportError, OSError):
        return None


def missing() -> list[str]:
    return [name for name in SETTINGS if not setting(name)]


def fetch() -> dict[str, Any]:
    """A new backup of each live app. Raises ValueError with what went wrong."""
    absent = missing()
    if absent:
        raise ValueError("mangler innstillinger: " + ", ".join(absent) + " (se adjust_app/README.md)")
    from consensus_app import admin as consensus_admin
    from validation_app import admin as validation_admin

    said = {}
    for name, module, prefix in (("konsensus", consensus_admin, "CONSENSUS"),
                                 ("validering", validation_admin, "VALIDATION")):
        args = argparse.Namespace(api=setting(f"{prefix}_API"), key=setting(f"{prefix}_ADMIN_KEY"), out=None)
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                module.backup(args)
        except SystemExit as e:          # the admin scripts exit on an HTTP error
            raise ValueError(f"{name}: {e}") from None
        except OSError as e:
            raise ValueError(f"{name}: får ikke kontakt ({e})") from None
        said[name] = out.getvalue().strip()
    return said

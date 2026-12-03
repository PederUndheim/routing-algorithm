"""Where users and their feedback live: Azure Table Storage, or a local file log.

The consensus app's design, which carries the meetings without a loss:

    users     one row per user: name, regions, when made
    current   one row per (user, corridor): the feedback as it stands
    history   one row per write, never changed or removed: the patch and when

History is written first, and a retry carries the same `op_id`, so a write
that dies halfway is completed by the client's retry and never counted twice.
`current` can always be rebuilt from history.

The partition of current and history is the user: each user writes only
their own rows.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Protocol

from .feedback import TEST_USER, complete, make_id, normal_name


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class NameTaken(Exception):
    pass


class UnknownUser(Exception):
    pass


class Store(Protocol):
    name: str

    def users(self) -> list[dict[str, Any]]: ...
    def add_user(self, name: str, regions: list[str]) -> dict[str, Any]: ...
    def set_regions(self, user: str, regions: list[str]) -> dict[str, Any]: ...
    def feedback(self, user: str) -> dict[int, dict[str, Any]]: ...
    def apply(self, user: str, corridor: int, patch: dict[str, Any],
              op_id: str, client_ts: str) -> dict[str, Any]: ...
    def reset(self, user: str) -> int: ...
    def dump(self) -> dict[str, Any]: ...


def _with_test(users: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every user, oldest first, and the test user last unless it has regions of its own."""
    users = sorted(users, key=lambda u: u["createdAt"])
    test = next((u for u in users if u["id"] == TEST_USER["id"]), None)
    users = [u for u in users if u["id"] != TEST_USER["id"]]
    return users + [{**TEST_USER, "createdAt": "", **(test or {}), "test": True}]


# --- local ---------------------------------------------------------------

class FileStore:
    """An append-only log in `root/log.jsonl`, replayed into memory on start."""

    name = "file"

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.log = self.root / "log.jsonl"
        self._lock = threading.Lock()
        self._users: dict[str, dict[str, Any]] = {}
        self._current: dict[str, dict[int, dict[str, Any]]] = {}
        self._history: list[dict[str, Any]] = []
        self._ops: set[tuple[str, str]] = set()
        if self.log.exists():
            for line in self.log.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._replay(json.loads(line))

    def _replay(self, event: dict[str, Any]) -> None:
        kind = event["type"]
        if kind == "user":
            self._users[event["user"]["id"]] = dict(event["user"])
            return
        user = event["userId"]
        if kind == "regions":
            self._users.setdefault(user, {**TEST_USER, "createdAt": ""})["regions"] = event["regions"]
            return
        if kind == "reset":
            self._current.pop(user, None)
            self._history = [h for h in self._history if h["userId"] != user]
            self._ops = {op for op in self._ops if op[0] != user}
            return
        self._history.append(event)
        self._ops.add((user, event["opId"]))
        row = self._current.setdefault(user, {}).setdefault(event["corridor"], {})
        row.update(event["patch"])
        row["updatedAt"] = event["serverTs"]

    def _append(self, event: dict[str, Any]) -> None:
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def _event(self, event: dict[str, Any]) -> None:
        self._append(event)
        self._replay(event)

    def users(self) -> list[dict[str, Any]]:
        with self._lock:
            return _with_test([dict(u) for u in self._users.values()])

    def add_user(self, name: str, regions: list[str]) -> dict[str, Any]:
        with self._lock:
            if any(normal_name(u["name"]) == normal_name(name) for u in self._users.values()) \
                    or normal_name(name) == normal_name(TEST_USER["name"]):
                raise NameTaken(name)
            user = {"id": make_id(name, set(self._users)), "name": name, "regions": regions, "createdAt": _now()}
            self._event({"type": "user", "user": user})
            return dict(user)

    def set_regions(self, user: str, regions: list[str]) -> dict[str, Any]:
        with self._lock:
            if user not in self._users and user != TEST_USER["id"]:
                raise UnknownUser(user)
            self._event({"type": "regions", "userId": user, "regions": regions, "serverTs": _now()})
            return next(u for u in _with_test(list(self._users.values())) if u["id"] == user)

    def _known(self, user: str) -> None:
        if user not in self._users and user != TEST_USER["id"]:
            raise UnknownUser(user)

    def feedback(self, user: str) -> dict[int, dict[str, Any]]:
        with self._lock:
            self._known(user)
            return {cid: complete(v) for cid, v in self._current.get(user, {}).items()}

    def apply(self, user: str, corridor: int, patch: dict[str, Any],
              op_id: str, client_ts: str) -> dict[str, Any]:
        with self._lock:
            self._known(user)
            if (user, op_id) not in self._ops:
                self._event({"type": "patch", "userId": user, "corridor": corridor, "patch": patch,
                             "opId": op_id, "clientTs": client_ts, "serverTs": _now()})
            return complete(self._current[user][corridor])

    def reset(self, user: str) -> int:
        with self._lock:
            count = len(self._current.get(user, {}))
            self._event({"type": "reset", "userId": user, "serverTs": _now()})
            return count

    def dump(self) -> dict[str, Any]:
        with self._lock:
            current = [{"userId": u, "corridor": cid, **complete(v)}
                       for u, rows in self._current.items() for cid, v in rows.items()]
            return {"users": _with_test([dict(u) for u in self._users.values()]),
                    "current": current, "history": list(self._history), "dumpedAt": _now()}


# --- Azure ---------------------------------------------------------------

USERS_TABLE = "users"
CURRENT_TABLE = "current"
HISTORY_TABLE = "history"
USERS_PARTITION = "u"


def _row(corridor: int) -> str:
    return f"{corridor:04d}"


class TableStore:
    """Azure Table Storage: tables kvalusers, kvalcurrent, kvalhistory."""

    name = "azure-tables"

    def __init__(self, connection_string: str, prefix: str = "kval") -> None:
        from azure.data.tables import TableServiceClient

        self._service = TableServiceClient.from_connection_string(connection_string)
        self._prefix = prefix
        for table in (USERS_TABLE, CURRENT_TABLE, HISTORY_TABLE):
            self._service.create_table_if_not_exists(prefix + table)
        # A TableClient per thread: the SDK does not promise a shared one is safe.
        self._local = threading.local()
        # Two people creating the same name at once: one gets it.
        self._user_lock = threading.Lock()

    def _table(self, name: str):
        clients = getattr(self._local, "clients", None)
        if clients is None:
            clients = self._local.clients = {}
        if name not in clients:
            clients[name] = self._service.get_table_client(self._prefix + name)
        return clients[name]

    @staticmethod
    def _user(entity: dict[str, Any]) -> dict[str, Any]:
        return {"id": entity["RowKey"], "name": entity["name"],
                "regions": json.loads(entity.get("regions") or "[]"), "createdAt": entity.get("createdAt", "")}

    def _all_users(self) -> list[dict[str, Any]]:
        return [self._user(e) for e in self._table(USERS_TABLE).query_entities(
            "PartitionKey eq @p", parameters={"p": USERS_PARTITION})]

    def users(self) -> list[dict[str, Any]]:
        return _with_test(self._all_users())

    def add_user(self, name: str, regions: list[str]) -> dict[str, Any]:
        from azure.core.exceptions import ResourceExistsError

        with self._user_lock:
            existing = self._all_users()
            if any(normal_name(u["name"]) == normal_name(name) for u in existing) \
                    or normal_name(name) == normal_name(TEST_USER["name"]):
                raise NameTaken(name)
            user = {"id": make_id(name, {u["id"] for u in existing}), "name": name,
                    "regions": regions, "createdAt": _now()}
            try:
                self._table(USERS_TABLE).create_entity({
                    "PartitionKey": USERS_PARTITION, "RowKey": user["id"], "name": name,
                    "regions": json.dumps(regions, ensure_ascii=False), "createdAt": user["createdAt"]})
            except ResourceExistsError:
                raise NameTaken(name) from None   # another replica made it first
            return user

    def set_regions(self, user: str, regions: list[str]) -> dict[str, Any]:
        from azure.core.exceptions import ResourceNotFoundError
        from azure.data.tables import UpdateMode

        table = self._table(USERS_TABLE)
        if user == TEST_USER["id"]:
            table.upsert_entity({"PartitionKey": USERS_PARTITION, "RowKey": user, "name": TEST_USER["name"],
                                 "regions": json.dumps(regions, ensure_ascii=False), "createdAt": ""},
                                mode=UpdateMode.MERGE)
        else:
            try:
                table.update_entity({"PartitionKey": USERS_PARTITION, "RowKey": user,
                                     "regions": json.dumps(regions, ensure_ascii=False)}, mode=UpdateMode.MERGE)
            except ResourceNotFoundError:
                raise UnknownUser(user) from None
        return next(u for u in self.users() if u["id"] == user)

    def _known(self, user: str) -> None:
        from azure.core.exceptions import ResourceNotFoundError

        if user == TEST_USER["id"]:
            return
        try:
            self._table(USERS_TABLE).get_entity(USERS_PARTITION, user, select=["RowKey"])
        except ResourceNotFoundError:
            raise UnknownUser(user) from None

    @staticmethod
    def _from_entity(entity: dict[str, Any]) -> dict[str, Any]:
        row = {k: v for k, v in entity.items() if k not in ("PartitionKey", "RowKey")}
        if row.get("kast") == "":   # Table Storage has no null
            row["kast"] = None
        return complete(row)

    def feedback(self, user: str) -> dict[int, dict[str, Any]]:
        self._known(user)
        rows = self._table(CURRENT_TABLE).query_entities("PartitionKey eq @u", parameters={"u": user})
        return {int(e["RowKey"]): self._from_entity(e) for e in rows}

    def apply(self, user: str, corridor: int, patch: dict[str, Any],
              op_id: str, client_ts: str) -> dict[str, Any]:
        from azure.core.exceptions import ResourceExistsError
        from azure.data.tables import UpdateMode

        self._known(user)
        server_ts = _now()
        try:
            self._table(HISTORY_TABLE).create_entity({
                "PartitionKey": user, "RowKey": f"{_row(corridor)}_{op_id}", "corridor": corridor,
                "patch": json.dumps(patch, ensure_ascii=False), "clientTs": client_ts, "serverTs": server_ts})
        except ResourceExistsError:
            pass   # a retry of a write whose history row already landed
        entity = {k: ("" if k == "kast" and v is None else v) for k, v in patch.items()}
        self._table(CURRENT_TABLE).upsert_entity(
            {"PartitionKey": user, "RowKey": _row(corridor), **entity, "updatedAt": server_ts},
            mode=UpdateMode.MERGE)
        return self._from_entity(self._table(CURRENT_TABLE).get_entity(user, _row(corridor)))

    def reset(self, user: str) -> int:
        count = 0
        for name in (CURRENT_TABLE, HISTORY_TABLE):
            table = self._table(name)
            for entity in list(table.query_entities("PartitionKey eq @u", parameters={"u": user},
                                                    select=["PartitionKey", "RowKey"])):
                table.delete_entity(entity["PartitionKey"], entity["RowKey"])
                count += name == CURRENT_TABLE
        return count

    def dump(self) -> dict[str, Any]:
        current = [{"userId": e["PartitionKey"], "corridor": int(e["RowKey"]), **self._from_entity(e)}
                   for e in self._table(CURRENT_TABLE).list_entities()]
        history = [{"userId": e["PartitionKey"], "corridor": e["corridor"], "patch": json.loads(e["patch"]),
                    "opId": e["RowKey"].split("_", 1)[1], "clientTs": e["clientTs"], "serverTs": e["serverTs"]}
                   for e in self._table(HISTORY_TABLE).list_entities()]
        history.sort(key=lambda h: h["serverTs"])
        return {"users": self.users(), "current": current, "history": history, "dumpedAt": _now()}


def open_store(data_dir: Path) -> Store:
    """TableStore when a connection string is set, else a FileStore in `data_dir`."""
    connection = os.environ.get("QC_TABLES_CONNECTION")
    if connection:
        return TableStore(connection)
    return FileStore(data_dir)

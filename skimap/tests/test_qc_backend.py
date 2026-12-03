"""The quality check API end to end, on the file store, over real HTTP."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from qc_app.backend import server as server_module
from qc_app.backend.feedback import Corridors
from qc_app.backend.store import FileStore

CODE, ADMIN = "kode-ø", "admin-1"


class QcApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        corridors = self.root / "corridors.json"
        corridors.write_text(json.dumps({"regions": ["Lyngen", "Tromsø", "Sunnmøre"],
                                         "classes": {"5": "blue", "6": "red", "7": "green"}}), encoding="utf-8")
        self.corridors = Corridors(corridors)
        self._start()

    def _start(self) -> None:
        server_module.WRONG_CODE_DELAY_S = 0
        self.server = server_module.make_server(
            "127.0.0.1", 0, FileStore(self.root / "store"), self.corridors,
            access_code=CODE, admin_key=ADMIN, allowed_origins={"http://example.test"})
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def tearDown(self) -> None:
        self._stop()
        self.tmp.cleanup()

    def call(self, method: str, path: str, body=None, *, code=CODE, admin=None):
        headers = {"Content-Type": "application/json", "X-Access-Code": quote(code)}
        if admin is not None:
            headers["X-Admin-Key"] = admin
        data = None if body is None else json.dumps(body).encode()
        request = Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urlopen(request) as response:
                return response.status, json.loads(response.read())
        except HTTPError as e:
            return e.code, json.loads(e.read())

    def user(self, name="Kari Nordmann", regions=("Lyngen",)):
        return self.call("POST", "/api/users", {"name": name, "regions": list(regions)})

    def patch(self, user: str, corridor: int, patch: dict, op: str = "op000001"):
        return self.call("POST", "/api/feedback", {"user": user, "corridor": corridor, "patch": patch,
                                                   "opId": op, "clientTs": "t"})

    def test_needs_the_code(self) -> None:
        self.assertEqual(self.call("GET", "/api/users", code="feil")[0], 401)
        status, users = self.call("GET", "/api/users")
        self.assertEqual(status, 200)
        self.assertEqual(users, [])     # no test user

    def test_users_are_made_and_listed_for_all(self) -> None:
        status, kari = self.user("  Kari   Nordmann ", ["Tromsø", "Lyngen"])
        self.assertEqual(status, 200)
        self.assertEqual(kari["name"], "Kari Nordmann")
        self.assertEqual(kari["id"], "kari-nordmann")
        self.assertEqual(kari["regions"], ["Lyngen", "Tromsø"])   # map order
        self.assertEqual(self.user("Bjørn Ås")[1]["id"], "bjorn-as")
        self.assertEqual(self.user("kari nordmann")[0], 409)       # taken, whatever the case
        test_named = self.user("Test")[1]
        self.assertEqual(test_named["id"], "test-2")                # the old test id stays reserved
        self.assertEqual(self.user("")[0], 400)
        self.assertEqual(self.user("Ola", [])[0], 400)
        self.assertEqual(self.user("Ola", ["Atlantis"])[0], 400)
        names = [u["name"] for u in self.call("GET", "/api/users")[1]]
        self.assertEqual(names, ["Kari Nordmann", "Bjørn Ås", "Test"])   # a real user called Test

    def test_regions_can_change(self) -> None:
        kari = self.user()[1]
        status, after = self.call("POST", "/api/regions", {"user": kari["id"], "regions": ["Sunnmøre"]})
        self.assertEqual((status, after["regions"]), (200, ["Sunnmøre"]))
        self.assertEqual(self.call("POST", "/api/regions", {"user": "nobody", "regions": ["Lyngen"]})[0], 404)

    def test_feedback_is_per_user_and_survives_a_restart(self) -> None:
        kari = self.user()[1]["id"]
        ola = self.user("Ola")[1]["id"]
        status, body = self.patch(kari, 5, {"kast": "red"})
        self.assertEqual((status, body["feedback"]["kast"], body["feedback"]["note"]), (200, "red", ""))
        self.patch(kari, 5, {"note": "brattere enn det ser ut"}, op="op000002")
        self.patch(ola, 6, {"note": "ok"}, op="op000003")
        self._stop()
        self._start()
        mine = self.call("GET", f"/api/feedback?user={kari}")[1]["feedback"]
        self.assertEqual(mine, {"5": {"kast": "red", "note": "brattere enn det ser ut",
                                      "updatedAt": mine["5"]["updatedAt"]}})
        self.assertEqual(list(self.call("GET", f"/api/feedback?user={ola}")[1]["feedback"]), ["6"])

    def test_feedback_is_checked(self) -> None:
        kari = self.user()[1]["id"]
        self.assertEqual(self.patch(kari, 5, {"kast": "blue"})[0], 400)    # the map's own class
        self.assertEqual(self.patch(kari, 5, {"kast": "purple"})[0], 400)
        self.assertEqual(self.patch(kari, 5, {"size": 1})[0], 400)
        self.assertEqual(self.patch(kari, 99, {"note": "x"})[0], 400)      # not on the map
        self.assertEqual(self.patch("nobody", 5, {"note": "x"})[0], 404)
        self.assertEqual(self.patch(kari, 5, {"kast": None})[0], 200)

    def test_a_retry_is_not_counted_twice(self) -> None:
        kari = self.user()[1]["id"]
        self.patch(kari, 5, {"kast": "red"}, op="sameop01")
        self.patch(kari, 5, {"kast": "red"}, op="sameop01")
        dump = self.call("GET", "/api/admin/dump", admin=ADMIN)[1]
        self.assertEqual(len(dump["history"]), 1)

    def test_there_is_no_test_user(self) -> None:
        kari = self.user()[1]["id"]
        self.patch(kari, 5, {"note": "x"})
        self.assertEqual(self.patch("test", 5, {"note": "y"}, op="op000009")[0], 404)
        self.assertEqual(self.call("GET", "/api/feedback?user=test")[0], 404)
        self.assertEqual(self.call("POST", "/api/regions", {"user": "test", "regions": ["Lyngen"]})[0], 404)
        self.assertEqual(self.call("POST", "/api/reset", {"user": kari})[0], 404)     # no reset route
        self.assertEqual(len(self.call("GET", f"/api/feedback?user={kari}")[1]["feedback"]), 1)

    def test_there_are_no_track_tiles(self) -> None:
        self.assertEqual(self.call("GET", "/tiles/tracks/index.json?code=dev")[0], 404)

    def test_admin_needs_its_key(self) -> None:
        self.assertEqual(self.call("GET", "/api/admin/dump")[0], 401)
        self.assertEqual(self.call("GET", "/api/admin/dump", admin="feil")[0], 401)

    def test_new_users_are_rate_limited(self) -> None:
        server_module.NEW_USERS_PER_HOUR = 2
        self._stop()
        self._start()
        self.assertEqual(self.user("A")[0], 200)
        self.assertEqual(self.user("B")[0], 200)
        self.assertEqual(self.user("C")[0], 429)
        server_module.NEW_USERS_PER_HOUR = 20


if __name__ == "__main__":
    unittest.main()

"""The playground: what each kind of damage does to both reports, over real HTTP on this computer."""
import http.client
import json
import threading

from feedcheck import scenarios
from feedcheck.__main__ import make_server
from tests.helpers import DAY, REVIEWER, Case

PRESETS = {p["id"]: p for p in scenarios.presets()}

# What a person expects from each damage, worked out by hand from the four parcels: L01 on time, L02 late, L03 unusable, L04 late.
EXPECTED = {
    "none": ([1, 3], [1, 3]),
    "lost": ([1, 2], "INVENTORY_MISMATCH"),
    "twice": ([2, 3], "CONFLICTING_DUPLICATE"),
    "stranger": ([2, 3], "INVENTORY_MISMATCH"),
    "garbled": ([1, 2], "UNEXPECTED_REJECTS"),
    "loop": ("PageUnavailable", "REPEATED_CURSOR"),
    "renamed": ("KeyError", "SCHEMA_DRIFT"),
    "silent": ("KeyError", "SCHEMA_DRIFT"),
}


class Server(Case):
    def setUp(self):
        super().setUp()
        self.server = make_server(self.path, 0)
        thread = threading.Thread(target=self.server.serve_forever)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        text = body if isinstance(body, str) else json.dumps(body)
        connection.request(method, path, text if method == "POST" else None, {"Content-Type": "application/json", **headers})
        response = connection.getresponse()
        data = response.read().decode("utf-8")
        connection.close()
        return response.status, json.loads(data) if "json" in response.headers["Content-Type"] else data

    def send(self, name):
        return self.call("POST", "/api/send", {k: PRESETS[name][k] for k in ("pages", "notice")})[1]

    def test_every_damage_against_both_reports(self):
        self.assertEqual(set(PRESETS), set(EXPECTED))
        for name, (plain, checked) in EXPECTED.items():
            with self.subTest(name):
                state = self.send(name)
                self.assertEqual((state["preset"], state["truth"]["display"]), (name, "33.3%"))
                seen = [state["plain"]["numerator"], state["plain"]["denominator"]] if "numerator" in state["plain"] else state["plain"]["error"].split(":")[0]
                self.assertEqual(seen, plain)
                seen = [state["checked"]["numerator"], state["checked"]["denominator"]] if "numerator" in state["checked"] else state["checked"]["code"]
                self.assertEqual(seen, checked)

    def test_repair_story(self):
        run = self.send("renamed")["runs"][0]
        proposal = self.call("POST", "/api/propose", {"run": run["id"]})[1]["proposals"][0]
        decision = {"proposal": proposal["id"], "digest": proposal["digest"], "decision": "approve", "reviewer": REVIEWER}
        self.assertEqual(self.call("POST", "/api/decide", decision)[1]["checked"]["status"], "unavailable")
        self.assertEqual(self.call("POST", "/api/decide", decision)[0], 409)
        state = self.call("POST", "/api/import", {})[1]
        self.assertEqual((state["checked"]["display"], state["checked"]["reviewer"]), ("33.3%", REVIEWER))
        self.assertEqual(self.call("GET", "/api/state")[1], state, "a reload must show the same story")
        older = self.call("POST", "/api/report", {"day": DAY, "revision": "S1"})[1]
        self.assertEqual((older["display"], older["older_export"]), ("50.0%", True))

    def test_silent_rename_cannot_be_repaired(self):
        run = self.send("silent")["runs"][0]
        self.assertEqual(self.call("POST", "/api/propose", {"run": run["id"]})[1]["code"], "DOC_EVIDENCE_MISSING")

    def test_new_field_and_hub_typed_by_hand_keep_the_number_and_warn(self):
        first, last = PRESETS["none"]["pages"]
        state = self.call("POST", "/api/send", {"pages": [first, last.replace('"id": "L04", "hub": "North"', '"id": "L04", "weight_kg": 2, "hub": "East"')], "notice": False})[1]
        self.assertEqual(state["checked"]["display"], "33.3%")
        self.assertIn("'weight_kg'", state["checked"]["warning"])
        self.assertIn("'East'", state["checked"]["warning"])
        self.assertIsNone(self.send("none")["checked"]["warning"], "the next file starts clean")

    def test_file_typed_by_hand(self):
        for pages in (["", ""], ["{", "}"], ["[1]", "null"], ["é" * 100, "\ud800"], ['{"revision":"S2","items":[7],"next":null}', ""]):
            status, state = self.call("POST", "/api/send", {"pages": pages, "notice": False})
            self.assertEqual((status, state["checked"]["status"], state["truth"]) if status == 200 else status,
                             (200, "unavailable", None) if status == 200 else 400, pages)

    def test_bad_requests_are_refused_and_change_nothing(self):
        before = list(self.db.iterdump())
        for path, body in (("send", "{"), ("send", "[]"), ("send", "["  * 9000), ("send", {}), ("send", {"pages": ["a"], "notice": True}),
                           ("send", {"pages": ["a", 5], "notice": True}), ("send", "x" * 200_000), ("propose", {"run": None}), ("propose", {"run": []}),
                           ("propose", '{"run": 1e400}'), ("propose", {"run": 10 ** 30}), ("decide", {"proposal": None}), ("report", {})):
            self.assertEqual(self.call("POST", f"/api/{path}", body)[0], 400, (path, str(body)[:40]))
        self.assertEqual(self.call("POST", "/api/report", {"day": "9999-12-31"})[1]["code"], "BAD_DAY")
        self.assertEqual(self.call("GET", "/../README.md")[0], 404)
        self.assertEqual(self.call("POST", "/api/reset", {})[0], 404)
        for length in ("abc", "-5"):
            self.assertEqual(self.call("POST", "/api/import", "", **{"Content-Length": length})[0], 400)
        self.assertEqual(list(self.db.iterdump()), before)

    def test_other_websites_cannot_use_the_server(self):
        before = list(self.db.iterdump())
        good = {k: PRESETS["none"][k] for k in ("pages", "notice")}
        self.assertEqual(self.call("POST", "/api/send", good, Host="evil.example")[0], 403)
        self.assertEqual(self.call("GET", "/api/state", Host="evil.example")[0], 403)
        self.assertEqual(self.call("POST", "/api/send", good, Origin="https://evil.example")[0], 403)
        self.assertEqual(self.call("POST", "/api/send", good, **{"Content-Type": "text/plain"})[0], 403)
        self.assertEqual(list(self.db.iterdump()), before)

    def test_bigger_file_loses_more_and_more_late_parcels(self):
        """400 parcels, 284 on time. By hand: the truth stays 284 of 400, and four lost parcels are exactly 1% of the list."""
        status, many = self.call("GET", "/api/many")
        self.assertEqual((status, many["truth"], len(many["parcels"])), (200, {"numerator": 284, "denominator": 400}, 400))
        self.assertEqual([r["plain"] for r in many["results"]], [{"numerator": 284, "denominator": 400 - n} for n in range(9)])
        checked = [r["checked"] for r in many["results"]]
        self.assertEqual((checked[0]["status"], checked[0]["numerator"], checked[0]["denominator"]), ("answer", 284, 400))
        self.assertEqual([c.get("display") for c in checked[1:5]], ["71.0% to 71.3%", "71.0% to 71.5%", "71.0% to 71.8%", "71.0% to 72.0%"])
        self.assertEqual([c["status"] for c in checked[5:]], ["unavailable"] * 4)
        for n in range(1, 5):
            self.assertEqual([d["shipment_id"] for d in checked[n]["doubt"]], sorted(many["lost"][:n]))
        self.assertEqual(self.call("GET", "/api/state")[1]["preset"], "lost", "the visitor's own file must not change")

    def test_page_is_served(self):
        status, page = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("<h1 id=\"headline\">", page)

    def test_second_copy_cannot_share_the_port(self):
        with self.assertRaises(OSError):
            make_server(self.path, self.server.server_port)

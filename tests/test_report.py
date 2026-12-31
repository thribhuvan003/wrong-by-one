"""F6 and F7: the number, its evidence, and refusing to give one."""
import sqlite3
import unittest
from unittest import mock

from feedcheck.report import report
from tests.helpers import DAY, LABELS, Case, items, source


class Report(Case):
    def report(self, day=DAY, revision=None, edit=None):
        return report(self.path, source(edit), day, revision)

    def assert_values(self, answer, expected):
        self.assertEqual(answer["status"], "answer", answer)
        for key, value in expected.items():
            self.assertEqual(answer[key], value, key)

    def assert_no_number(self, answer, status, code):
        self.assertEqual((answer["status"], answer["code"]), (status, code), answer)
        self.assertFalse({"numerator", "denominator", "display", "sql"} & set(answer))

    def publish_s2(self, edit=None):
        """S2 with the repair approved. Edits reach the reviewed copy too, so they count as the carrier's original file."""
        self.approve_repair()
        if edit:
            self.db.execute("UPDATE raw_page SET body = ? WHERE run_id = 2", (source(edit).page("S2", None),))
        self.assertEqual(self.run_import("S2", edit)["state"], "published")


class OnS1(Report):
    def setUp(self):
        super().setUp()
        self.run_import("S1")

    def clear(self):
        self.db.executescript("DELETE FROM shipment; DELETE FROM raw_row; DELETE FROM raw_page; DELETE FROM listed; DELETE FROM run;")

    def test_one_of_two(self):
        self.assert_values(self.report(), LABELS["S1_M1"]["q1"])

    def test_blocked_new_export_gives_no_number(self):
        self.run_import("S2")
        self.assert_no_number(self.report(), "unavailable", "SCHEMA_DRIFT")

    def test_older_export_is_given_only_when_named_and_is_labelled(self):
        self.assertFalse(self.report(revision="S1")["older_export"])
        self.run_import("S2")
        answer = self.report(revision="S1")
        self.assertEqual((answer["display"], answer["older_export"]), ("50.0%", True))

    def test_damaged_new_export_never_leaves_the_old_number_looking_current(self):
        self.run_import("S2", lambda d: d["pages"]["S2"][0].update(body='{"revision":"S2","items":[{"id":"\\ud800"}],"next":null}'))
        self.assert_no_number(self.report(), "unavailable", "BAD_PAGE")

    def test_blocked_second_copy_adds_a_warning(self):
        self.assertIsNone(self.report()["warning"])
        self.run_import("S1", lambda d: items(d, "S1", 0)[0].update(actual="2026-12-15T09:00:00Z"))
        answer = self.report()
        self.assertEqual(answer["display"], "50.0%")
        self.assertIn("different content", answer["warning"])

    def test_new_field_and_new_hub_are_named_in_the_warning(self):
        self.clear()
        self.run_import("S1", lambda d: items(d, "S1", 0)[0].update(hub="East", cancelled=True))
        answer = self.report()
        self.assertEqual((answer["numerator"], answer["denominator"]), (1, 2))
        self.assertEqual(answer["warning"], "New field in this file, not used: 'cancelled'. New hub in this file, counted like the others: 'East'.")
        self.assertEqual(sum(group["denominator"] for group in answer["groups"].values()), 2)

    def test_new_names_do_not_hide_a_blocked_second_copy(self):
        self.clear()
        self.run_import("S1", lambda d: items(d, "S1", 0)[0].update(cancelled=True))
        self.run_import("S1", lambda d: items(d, "S1", 0)[0].update(actual="2026-12-15T09:00:00Z"))
        self.assertRegex(self.report()["warning"], "different content.*'cancelled'")

    def test_a_flood_of_new_names_is_cut_but_counted(self):
        self.clear()
        self.run_import("S1", lambda d: items(d, "S1", 0)[0].update({f"field{n}": 1 for n in range(9)} | {"x" * 5000: 1}))
        warning = self.report()["warning"]
        self.assertIn("New fields in this file, not used: 'field0', 'field1', 'field2', 'field3', 'field4' and 5 more.", warning)
        self.assertLess(len(warning), 500)

    def test_day_without_deliveries_has_no_rate(self):
        answer = self.report("2026-12-14")
        self.assertEqual((answer["denominator"], answer["display"]), (0, "No eligible deliveries"))

    def test_nothing_imported(self):
        self.clear()
        self.assert_no_number(self.report(), "unavailable", "NOT_IMPORTED")

    def test_even_a_broken_query_cannot_write(self):
        with mock.patch("feedcheck.report.SQL", "DELETE FROM shipment"), self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
            self.report()


class OnS2(Report):
    def test_a01_one_of_three_with_evidence(self):
        self.publish_s2()
        answer = self.report()
        self.assert_values(answer, LABELS["S2_M2"]["q1"])
        self.assertEqual([(e["shipment_id"], e["ref"]) for e in answer["excluded"]], [("L03", "S2/p2/1")])
        self.assertIn('"delivered_at":"2026-12-15T15:20:00Z"', answer["rows"][2]["original_json"])
        counted = self.db.execute(answer["sql"], answer["parameters"]).fetchall()
        self.assertEqual([sum(r[key] for r in counted) for key in ("numerator", "denominator")],
                         [answer["numerator"], answer["denominator"]], "the SQL shown must give the answer shown")

    def test_a02_by_hub(self):
        self.publish_s2()
        self.assertEqual(self.report()["groups"], LABELS["S2_M2"]["q2"])

    def test_a04_retired_rule_is_never_used_for_a_current_day(self):
        self.publish_s2()
        self.assertEqual(self.report(edit=lambda d: d["cards"][0].update(text="on-time delivery rate " * 20))["rule"], "OTD-2")
        self.assertEqual(self.report("2026-12-01")["rule"], "OTD-2")
        self.assert_no_number(self.report("2026-11-30"), "abstain", "NOT_COMPUTABLE")

    def test_no_rule_or_conflicting_rules_give_no_number(self):
        self.publish_s2()
        self.assert_no_number(self.report(edit=lambda d: d["cards"].pop(1)), "abstain", "NO_RULE")
        self.assert_no_number(self.report(edit=lambda d: d["cards"].append({**d["cards"][1], "id": "OTD-X"})), "abstain", "CONFLICTING_RULES")

    def test_not_a_real_day(self):
        for day in ("2026-02-30", "15 December", "2026-12-15' OR 1=1 --", "", None, 5):
            self.assert_no_number(self.report(day), "abstain", "BAD_DAY")

    def test_edges_of_the_day_and_the_deadline(self):
        def edit(d):
            for page in (0, 1):
                for item in items(d, "S2", page):
                    if item["id"] == "L01":
                        item.update(due="2026-12-15T00:00:00Z", delivered_at="2026-12-15T00:00:00Z")
                    if item["id"] == "L04":
                        item["due"] = "2026-12-16T00:00:00Z"
        self.publish_s2(edit)
        answer = self.report()
        self.assertEqual((answer["eligible"], answer["on_time"]), (["L01", "L02"], ["L01"]))

    def test_change_since_the_previous_export(self):
        self.publish_s2()
        change = self.report()["change"]
        self.assertEqual([change[k] for k in ("from", "display", "added", "removed", "restated")], ["S1", "50.0%", ["L04"], [], []])

    def test_restated_shipment_is_named(self):
        self.publish_s2(lambda d: items(d, "S2", 0)[0].update(delivered_at="2026-12-15T10:30:00Z"))
        answer = self.report()
        self.assertEqual((answer["display"], answer["change"]["restated"]), ("0.0%", ["L01"]))


if __name__ == "__main__":
    unittest.main()

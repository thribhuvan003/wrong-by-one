"""F2, F3, F5: read pages, check them, publish all or nothing."""
import sqlite3
import unittest
from unittest import mock

from feedcheck import importer
from feedcheck.importer import RowError, parse_utc, run_import
from feedcheck.source import FixtureSource, load_l1
from tests.helpers import LABELS, Case, items, source


class Publishing(Case):
    def check(self, run, expected):
        self.assertEqual(run["state"], expected["state"], run["reason"])
        rows = self.rows("SELECT ref, shipment_id, disposition, duplicate_of FROM raw_row WHERE run_id = ?", run["id"])
        self.assertEqual(len(rows), expected["raw_rows"])
        self.assertEqual({ref: first for ref, _, d, first in rows if d == "duplicate"}, expected["duplicates"])
        self.assertEqual({ref: i for ref, i, d, _ in rows if d == "quarantined"}, expected["quarantined"])
        self.assertEqual([i for i, in self.rows("SELECT shipment_id FROM shipment WHERE run_id = ? ORDER BY 1", run["id"])],
                         expected["accepted"])

    def test_c01_s1_publishes_two_rows_and_keeps_both_exclusions(self):
        self.check(self.run_import("S1"), LABELS["S1_M1"])

    def test_s2_with_the_approved_repair_publishes_three_rows(self):
        blocked = self.approve_repair()
        run = self.run_import("S2")
        self.check(run, LABELS["S2_M2"])
        self.assertEqual(run["parent_id"], blocked["id"])
        self.assertEqual(self.published(), ["S1", "S2"])

    def test_rerun_returns_the_published_run_and_adds_nothing(self):
        self.assertEqual(self.run_import("S1")["id"], self.run_import("S1")["id"])
        self.assertEqual((self.count("run"), self.count("raw_row"), self.count("shipment")), (1, 4, 2))

    def test_older_export_still_imports_with_the_old_field_after_a_repair(self):
        self.approve_repair()
        self.assertEqual(self.run_import("S1")["state"], "published")

    def new(self, run):
        return self.rows("SELECT kind, name, ref FROM novelty WHERE run_id = ? ORDER BY 1, 2", run["id"])

    def test_new_field_and_new_hub_pass_and_are_recorded(self):
        """The owner's rule: neither one touches the four fields the rate is made of, so the file is used and the reader is told."""
        self.approve_repair()
        run = self.run_import("S2", lambda d: items(d, "S2", 1)[2].update(cancelled=True, hub="East"))
        self.check(run, LABELS["S2_M2"])
        self.assertEqual(self.new(run), [("field", "cancelled", "S2/p2/2"), ("hub", "East", "S2/p2/2")])

    def test_new_field_beside_the_rows_passes_and_is_recorded(self):
        run = self.run_import("S1", lambda d: d["pages"]["S1"][0]["body"].update(schema_version=2))
        self.check(run, LABELS["S1_M1"])
        self.assertEqual(self.new(run), [("field", "schema_version", "S1/p1")])

    def test_nothing_new_records_nothing(self):
        self.assertEqual(self.new(self.run_import("S1")), [])

    def test_storage_failure_during_publish_changes_nothing(self):
        self.approve_repair()
        before = list(self.db.iterdump())
        self.db.execute("CREATE TEMP TRIGGER crash BEFORE INSERT ON main.shipment WHEN NEW.shipment_id = 'L04'"
                        " BEGIN SELECT RAISE(ABORT, 'crash'); END")
        with self.assertRaises(sqlite3.Error):
            self.run_import("S2")
        self.assertEqual(list(self.db.iterdump()), before)

    def test_interruption_between_pages_changes_nothing(self):
        class Interrupted(FixtureSource):
            def page(self, revision, cursor):
                if cursor:
                    raise KeyboardInterrupt
                return super().page(revision, cursor)
        with self.assertRaises(KeyboardInterrupt):
            run_import(self.db, Interrupted(load_l1()), "S1")
        self.assertEqual(self.count("run"), 0)
        self.assertEqual(self.run_import("S1")["state"], "published")


class Blocking(Case):
    def setUp(self):
        super().setUp()
        self.approve_repair()

    def blocked(self, code, edit, revision="S2", reviewed_page_changed=False):
        if reviewed_page_changed:
            self.db.execute("UPDATE raw_page SET body = ? WHERE run_id = 2", (source(edit).page("S2", None),))
        run = self.run_import(revision, edit)
        self.assertEqual((run["state"], run["reason"]["code"]), ("blocked", code))
        self.assertEqual(self.rows("SELECT * FROM shipment WHERE run_id = ?", run["id"]), [])
        self.assertEqual(self.published(), ["S1"])
        return run

    def test_c03_missing_expected_shipment(self):
        run = self.blocked(LABELS["C03"]["code"], lambda d: items(d, "S2", 1).pop())
        self.assertEqual((run["reason"]["missing"], run["reason"]["unexpected"]), (LABELS["C03"]["missing"], []))

    def test_c04_repeated_cursor_stops(self):
        run = self.blocked(LABELS["C04"]["code"], lambda d: d["pages"]["S2"][1]["body"].update(next="s2b"))
        self.assertEqual(len(self.rows("SELECT ref FROM raw_row WHERE run_id = ?", run["id"])), 5)

    def test_c06_unsupported_connector_is_refused_before_any_request(self):
        class NoRequests(FixtureSource):
            def page(self, revision, cursor):
                raise AssertionError("a page was requested")
        data = load_l1()
        data["docs"]["sections"]["D1.transport"] = "Send POST /shipments. Put the offset in the request body."
        run = run_import(self.db, NoRequests(data), "S2")
        self.assertEqual((run["state"], run["reason"]["code"]), ("blocked", "UNSUPPORTED_SOURCE"))

    def test_c06_right_address_without_a_cursor_is_refused_too(self):
        data = load_l1()
        data["docs"]["sections"]["D1.transport"] = "Send GET /shipments. Put the page number in the address."
        self.assertEqual(run_import(self.db, FixtureSource(data), "S2")["reason"]["code"], "UNSUPPORTED_SOURCE")

    # Checks on the shape of the feed. The inputs were invented here, during development.
    def test_missing_next_key_is_not_treated_as_the_last_page(self):
        self.blocked("BAD_PAGE", lambda d: d["pages"]["S2"][1]["body"].pop("next"))

    def test_page_from_another_revision(self):
        self.blocked("REVISION_MIXED", lambda d: d["pages"]["S2"][1]["body"].update(revision="S1"))

    def test_same_id_with_different_content(self):
        run = self.blocked("CONFLICTING_DUPLICATE", lambda d: items(d, "S2", 1)[0].update(hub="North"))
        self.assertEqual(run["reason"]["message"], "L02 was sent twice with different details, at S2/p1/1 and S2/p2/0.")  # not a row of S1

    def test_reject_that_was_not_permitted(self):
        run = self.blocked("UNEXPECTED_REJECTS", lambda d: items(d, "S2", 1)[2].update(due="soon"))
        self.assertEqual(run["reason"]["rejected"], ["L03", "L04"])
        self.assertEqual(run["reason"]["message"], "Unusable rows: L03, L04. Allowed: L03.")

    def test_delivery_recorded_after_the_export_was_taken(self):
        self.blocked("UNEXPECTED_REJECTS", lambda d: items(d, "S2", 1)[2].update(delivered_at="2027-06-01T00:00:00Z"))

    def test_row_without_a_usable_id(self):
        self.blocked("UNIDENTIFIABLE_ROW", lambda d: items(d, "S2", 1)[2].update(id=4))

    def test_unreachable_page(self):
        self.blocked("PAGE_UNAVAILABLE", lambda d: d["pages"]["S2"].pop())

    def test_too_many_pages(self):
        def edit(d):
            d["pages"]["S2"] = [{"cursor": f"c{n}" if n else None, "body": {"revision": "S2", "items": [], "next": f"c{n + 1}"}}
                                for n in range(9)]
        with mock.patch.object(importer, "MAX_PAGES", 5):
            self.blocked("TOO_LARGE", edit, reviewed_page_changed=True)

    def test_too_many_rows_across_pages(self):
        def edit(d):
            for page in (0, 1):
                items(d, "S2", page).extend([items(d, "S2", 0)[0]] * 49)
        with mock.patch.object(importer, "MAX_ROWS", 100):
            self.blocked("TOO_LARGE", edit, reviewed_page_changed=True)

    def test_changed_content_under_a_published_revision(self):
        self.blocked("REVISION_CONTENT_CHANGED", lambda d: items(d, "S1", 0)[0].update(actual="2026-12-15T09:54:00Z"), "S1")

    def test_damaged_page_text(self):
        good = source().page("S2", "s2b")
        for text in (good.replace('"next"', '"next": "s2a", "next"'), good.replace('"items"', "items"), good.replace("L04", "L\\ud800"), "[" * 200_000, "[]", ""):
            run = self.blocked("BAD_PAGE", lambda d: d["pages"]["S2"][1].update(body=text))
            self.assertEqual(self.rows("SELECT body FROM raw_page WHERE run_id = ? AND page = 2", run["id"]), [(text,)])

    def test_field_sent_twice_in_one_row(self):
        """One doubtful row, not a damaged page. In a file this small, one is already too many."""
        text = source().page("S2", "s2b").replace('"id": "L04"', '"id": "L04", "due": "2026-12-15T23:00:00Z"')
        run = self.blocked("UNEXPECTED_REJECTS", lambda d: d["pages"]["S2"][1].update(body=text))
        self.assertEqual(self.rows("SELECT count(*) FROM raw_row WHERE run_id = ? AND issue = 'a field is sent twice'", run["id"]), [(1,)])

    def test_hub_that_is_not_usable_text(self):
        for hub in (None, 5, "", "  ", ["North"], {"name": "North"}):
            with self.subTest(hub):
                run = self.blocked("UNEXPECTED_REJECTS", lambda d: items(d, "S2", 1)[2].update(hub=hub))
                self.assertEqual(run["reason"]["rejected"], ["L03", "L04"])

    def test_shipment_that_is_not_on_the_list(self):
        run = self.blocked("INVENTORY_MISMATCH", lambda d: items(d, "S2", 1).append({**items(d, "S2", 1)[2], "id": "L77"}))
        self.assertEqual((run["reason"]["missing"], run["reason"]["unexpected"]), ([], ["L77"]))

    def test_expected_reject_that_arrives_usable(self):
        self.blocked("UNEXPECTED_REJECTS", lambda d: items(d, "S2", 1)[1].update(delivered_at="2026-12-15T13:00:00Z"))

    def test_delivery_time_under_both_names_blocks_even_when_nothing_is_missing(self):
        run = self.blocked("SCHEMA_DRIFT", lambda d: items(d, "S2", 1)[2].update(actual="2026-12-15T09:00:00Z"))
        self.assertIn("actual and delivered_at", run["reason"]["message"])

    def test_missing_field_blocks_even_when_a_new_one_arrives(self):
        def edit(d):
            row = items(d, "S2", 1)[2]
            row["promised"] = row.pop("due")
        run = self.blocked("SCHEMA_DRIFT", edit)
        self.assertEqual((run["reason"]["missing_fields"], run["reason"]["unknown_fields"]), (["due"], ["promised"]))


class OldMapping(Case):
    def test_c02_renamed_field_blocks_and_keeps_the_observed_page(self):
        self.run_import("S1")
        run = self.run_import("S2")
        self.assertEqual((run["state"], run["reason"]["code"], run["reason"]["ref"]),
                         ("blocked", LABELS["S2_M1"]["code"], LABELS["S2_M1"]["locator"]))
        self.assertEqual((run["reason"]["missing_fields"], run["reason"]["unknown_fields"]), (["actual"], ["delivered_at"]))
        self.assertEqual(self.rows("SELECT ref FROM raw_row WHERE run_id = ?", run["id"]), [("S2/p1/0",), ("S2/p1/1",)])
        self.assertEqual(self.published(), [LABELS["S2_M1"]["current_revision"]])


class Timestamps(unittest.TestCase):
    def test_only_whole_seconds_with_a_zone(self):
        for good in ("2026-12-15T09:55:00Z", "2026-12-15T09:55:00+00:00", "2026-12-15T10:55:00+01:00", "2026-12-15T09:55:00.000Z"):
            self.assertEqual(parse_utc(good), "2026-12-15T09:55:00Z")
        for bad in ("bad-time", "2026-12-15T09:55:00", "2026-12-15 09:55:00Z", "2026-02-30T09:55:00Z", "0001-01-01T00:00:00+05:00",
                    "2026-12-15T09:55:00.5Z", "2026-12-15T09:55:00Z\n", None, 5):
            with self.assertRaises(RowError, msg=repr(bad)):
                parse_utc(bad)


if __name__ == "__main__":
    unittest.main()

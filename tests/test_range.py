"""A few doubtful rows in a large file: the report gives the lowest and highest the rate can be, never one confident number."""
import copy
import json
import unittest
from fractions import Fraction

from feedcheck.report import report
from tests.helpers import DAY, Case, source

DUE, EARLY, LATE = "2026-12-15T12:00:00Z", "2026-12-15T11:00:00Z", "2026-12-15T13:00:00Z"
PARCELS = [{"id": f"P{n:03}", "hub": "North", "due": DUE, "actual": EARLY if n < 150 else LATE} for n in range(200)]  # 150 of 200 on time


class Range(Case):
    def read(self, change=lambda rows, listed: None, unusable=(), text=lambda page: page):
        """One export of two pages holding 200 parcels, changed by the test. Returns the run and the report."""
        rows, listed = copy.deepcopy(PARCELS), [p["id"] for p in PARCELS]
        change(rows, listed)

        def edit(d):
            d["index"]["S1"].update(advertised_ids=listed, permitted_reject_ids=list(unusable))
            d["pages"]["S1"] = [{"cursor": None, "body": text(json.dumps({"revision": "S1", "items": rows[:100], "next": "b"}))},
                                {"cursor": "b", "body": {"revision": "S1", "items": rows[100:], "next": None}}]
        run = self.run_import("S1", edit)
        return run, report(self.path, source(edit), DAY)

    def clear(self):
        self.db.executescript("".join(f"DELETE FROM {t};" for t in ("novelty", "unresolved", "shipment", "raw_row", "raw_page", "listed", "run")))

    def assert_range(self, answer, low, high, doubtful):
        self.assertEqual(answer["status"], "range", answer)
        self.assertAlmostEqual(answer["low"], float(Fraction(*low)))
        self.assertAlmostEqual(answer["high"], float(Fraction(*high)))
        self.assertEqual([d["shipment_id"] for d in answer["doubt"]], doubtful)
        self.assertFalse({"numerator", "denominator"} & set(answer), "a range must not carry a number that looks exact")
        self.assertTrue(answer["low"] <= .75 <= answer["high"], "the true rate must lie inside")

    def test_nothing_in_doubt_gives_the_exact_number(self):
        _, answer = self.read()
        self.assertEqual((answer["status"], answer["numerator"], answer["denominator"]), ("answer", 150, 200))

    def test_one_missing_late_parcel(self):
        run, answer = self.read(lambda rows, listed: rows.pop())
        self.assertEqual(run["state"], "published")
        self.assert_range(answer, (150, 200), (151, 200), ["P199"])
        self.assertEqual(answer["display"], "75.0% to 75.5%")

    def test_new_field_puts_nothing_in_doubt(self):
        for change in (lambda rows, _: rows[0].update(cancelled=True), lambda rows, _: [row.update(weight_kg=2) for row in rows]):
            _, answer = self.read(change)
            self.assertEqual((answer["status"], answer["numerator"], answer["denominator"]), ("answer", 150, 200))
            self.clear()

    def test_repeat_that_differs_only_in_a_new_field_is_still_a_repeat(self):
        """The company added a column halfway through the file, so the second copy of P000 has it and the first has not."""
        run, answer = self.read(lambda rows, _: rows.append({**rows[0], "weight_kg": 2}))
        self.assertEqual((answer["status"], answer["numerator"], answer["denominator"]), ("answer", 150, 200))
        self.assertIn("'weight_kg'", answer["warning"])
        self.assertEqual(self.rows("SELECT duplicate_of FROM raw_row WHERE run_id = ? AND disposition = 'duplicate'", run["id"]), [("S1/p1/0",)])

    def test_two_versions_stay_in_doubt_even_when_a_new_field_arrives(self):
        for change in ({"actual": LATE}, {"due": EARLY}, {"hub": "South"}, {"actual": "noon"}):
            with self.subTest(change):
                _, answer = self.read(lambda rows, _: rows.append({**rows[0], "weight_kg": 2, **change}))
                self.assertEqual([d["shipment_id"] for d in answer["doubt"]], ["P000"])
                self.clear()

    def test_repeat_too_deep_to_compare_is_in_doubt_and_does_not_crash(self):
        deep = []
        for _ in range(1500):
            deep = [deep]
        _, answer = self.read(lambda rows, _: rows.append({**rows[0], "extra": deep}))
        self.assertEqual([d["shipment_id"] for d in answer["doubt"]], ["P000"])

    def test_range_also_carries_the_warning(self):
        _, answer = self.read(lambda rows, _: (rows.pop(), rows[0].update(hub="East")))
        self.assert_range(answer, (150, 200), (151, 200), ["P199"])
        self.assertIn("'East'", answer["warning"])

    def test_unreadable_time_and_two_versions_and_a_changed_field(self):
        for change, parcel in ((lambda rows, _: rows[0].update(actual="noon"), "P000"),
                               (lambda rows, _: rows.append({**rows[0], "actual": LATE}), "P000"),
                               (lambda rows, _: rows[0].update(delivered_at=LATE), "P000"),
                               (lambda rows, _: rows[0].update(actual="2027-01-01T00:00:00Z"), "P000"),
                               (lambda rows, _: rows[0].update(actual="1970-01-01T00:00:00Z"), "P000")):
            with self.subTest(parcel):
                _, answer = self.read(change)
                self.assert_range(answer, (149, 200), (150, 200), [parcel])
                self.clear()

    def test_field_sent_twice_in_one_row(self):
        """Python would silently keep the last value. Only that parcel is in doubt, not the other 199."""
        first = json.dumps(PARCELS[0])
        for twice, doubtful in ((first.replace('"due"', f'"due": "{LATE}", "due"'), ["P000"]),
                                (first.replace('"actual"', f'"actual": "{LATE}", "actual"'), ["P000"]),
                                (first.replace('"id"', '"id": "P199", "id"'), ["P000", "S1/p1/0"])):  # nobody can say which parcel it is
            with self.subTest(twice):
                run, answer = self.read(text=lambda page: page.replace(first, twice))
                self.assert_range(answer, (149, 199 + len(doubtful)), (149 + len(doubtful), 199 + len(doubtful)), doubtful)
                kept = self.rows("SELECT original_json FROM raw_row WHERE run_id = ? AND ref = 'S1/p1/0'", run["id"])[0][0]
                self.assertIn(LATE if doubtful == ["P000"] else "P199", kept, "both values must be kept as evidence")
                self.clear()

    def test_swapped_parcel_leaves_both_in_doubt(self):
        _, answer = self.read(lambda rows, listed: rows[0].update(id="X000"))
        self.assert_range(answer, (149, 201), (151, 201), ["P000", "X000"])

    def test_admitted_bad_row_that_arrives_usable_is_in_doubt(self):
        _, answer = self.read(unusable=["P000"])
        self.assert_range(answer, (149, 200), (150, 200), ["P000"])

    def test_admitted_bad_row_is_left_out_as_agreed(self):
        _, answer = self.read(lambda rows, listed: rows[0].update(actual="noon"), unusable=["P000"])
        self.assertEqual((answer["status"], answer["numerator"], answer["denominator"]), ("answer", 149, 199))

    def test_doubt_about_another_day_does_not_matter(self):
        run, answer = self.read(lambda rows, listed: rows[0].update(due="2026-12-14T12:00:00Z", actual="noon"))
        self.assertEqual((answer["status"], answer["numerator"], answer["denominator"]), ("answer", 149, 199))
        self.assertEqual(self.rows("SELECT shipment_id FROM unresolved WHERE run_id = ?", run["id"]), [("P000",)])

    def test_more_than_one_percent_in_doubt_gives_nothing(self):
        def lose(count):
            def change(rows, listed):
                del rows[-count:]
            return change
        self.assertEqual(self.read(lose(2))[1]["status"], "range")
        self.clear()
        run, answer = self.read(lose(3))
        self.assertEqual((run["state"], run["reason"]["missing"], answer["status"]), ("blocked", ["P197", "P198", "P199"], "unavailable"))

    def test_long_lists_are_cut_in_the_message_but_counted(self):
        def lose(rows, listed):
            del rows[100:]
        run, _ = self.read(lose)
        self.assertIn("and 50 more", run["reason"]["message"])
        self.assertEqual(self.rows("SELECT count(*) FROM unresolved"), [(100,)])


if __name__ == "__main__":
    unittest.main()

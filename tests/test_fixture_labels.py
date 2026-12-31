"""Checks the encoded fixture against the hand labels without using any application code."""
import ast
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = json.loads((ROOT / "fixtures/l1/pages.json").read_text("utf-8"))
INDEX = json.loads((ROOT / "fixtures/l1/index.json").read_text("utf-8"))
LABELS = json.loads((ROOT / "evaluation/labels/l1_visible.json").read_text("utf-8"))


def recount(revision, key):
    """Naive recount: last-write dict, ISO strings compared as text, no imports from the app."""
    rows = {i["id"]: i for page in PAGES[revision] for i in page["body"]["items"]}
    good = {k: v for k, v in rows.items() if v[key][:4].isdigit()}
    return sorted(good), sorted(k for k, v in good.items() if v[key] <= v["due"])


class FixtureLabels(unittest.TestCase):
    def test_labels_match_a_recount_from_raw_pages(self):
        for revision, key, name in (("S1", "actual", "S1_M1"), ("S2", "delivered_at", "S2_M2")):
            q1 = LABELS[name]["q1"]
            eligible, on_time = recount(revision, key)
            self.assertEqual((eligible, on_time), (q1["eligible"], q1["on_time"]))
            self.assertEqual((len(on_time), len(eligible)), (q1["numerator"], q1["denominator"]))
            self.assertEqual(sum(len(p["body"]["items"]) for p in PAGES[revision]), LABELS[name]["raw_rows"])

    def test_inventory_covers_every_id_in_the_pages(self):
        for revision, index in INDEX.items():
            seen = {i["id"] for page in PAGES[revision] for i in page["body"]["items"]}
            self.assertEqual(seen, set(index["advertised_ids"]))

    def test_application_never_mentions_the_answer_key(self):
        for path in (ROOT / "feedcheck").glob("*.py"):
            strings = [n.value for n in ast.walk(ast.parse(path.read_text("utf-8")))
                       if isinstance(n, ast.Constant) and isinstance(n.value, str)]
            for word in ("evaluation", "labels", "l1_visible"):
                self.assertFalse([s for s in strings if word in s], f"{path.name} mentions {word}")


if __name__ == "__main__":
    unittest.main()

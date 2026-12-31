"""The numbers shown to people must be the numbers that were measured."""
import json
import unittest
from statistics import median

from evaluation.benchmark import DAMAGE, METHODS, UNSEEN
from tests.helpers import ROOT


def evidence(name):
    return json.loads((ROOT / "evidence" / name).read_text("utf-8"))


ONE, TWO, THREE = (evidence(f"{n}-run.json")["accuracy"] for n in ("first", "second", "third"))  # each set's first run, kept as it was
NOW, CRASH, MUTANTS, DEV = evidence("benchmark.json"), evidence("crash.json"), evidence("mutants.json"), evidence("ai-dev.json")
NEWEST = ("ordinary", "strict SQL", "program", "program + Nemotron 3.5 Super", "program + tolerant reader")


def total(result, method, outcome, group="unseen", visible=True):
    return sum(row[method].get(outcome, 0) for row in result.values() if row["group"] == group and row["visible"] == visible)


def answers(result, group):
    """For each report: true answers, no number, wrong numbers. Damage that leaves no trace is counted apart."""
    return [(total(result, m, "right", group) + total(result, m, "range", group), total(result, m, "none", group), total(result, m, "wrong", group))
            for m in METHODS]


class Claims(unittest.TestCase):
    def setUp(self):
        self.page = (ROOT / "feedcheck" / "page.html").read_text("utf-8")
        self.readme = (ROOT / "README.md").read_text("utf-8")
        self.text = " ".join(self.readme.replace("*", "").split())

    def test_first_results(self):
        sets = (ONE, "unseen", 2600), (TWO, "second", 1400), (THREE, "third", 1600)
        for (result, group, files), line in zip(sets, ("Set one", "Set two", "Set three")):
            counts = answers(result, group)
            self.assertEqual([sum(row) for row in counts], [files] * 3)
            shown = next(row for row in self.readme.splitlines() if row.startswith(f"| {line}"))
            self.assertIn(f"{files:,} files", shown)
            self.assertEqual([cell.strip() for cell in shown.split("|")[2:5]], [" / ".join(f"{n:,}" for n in row) for row in counts])
        for true, none, wrong in answers(ONE, "unseen"):
            self.assertIn(f"{true:,} true answers, {none:,} with no number, {wrong:,} wrong", self.page)

    def test_newest_set(self):
        rows = evidence("ai-fresh.json")["rows"]
        self.assertEqual(len(rows), 120)
        self.assertTrue(all(row["strict SQL"] == row["program"] for row in rows))
        self.assertTrue(all(row["program"] == "wrong" for row in rows if not row["visible"]))
        table = self.readme.split("| 85 new damaged files |")[1].split("\n\n")[0].splitlines()
        for name, kinds in (("True answer", ("right", "range")), ("No number", ("none",)), ("Wrong number", ("wrong",))):
            shown = next(line for line in table if line.startswith(f"| {name}")).replace("*", "").split("|")[2:7]
            self.assertEqual([int(cell) for cell in shown], [sum(row["visible"] and row[m] in kinds for row in rows) for m in NEWEST])

    def test_dev_rescore_matches_readme(self):
        seen = DEV["leaves a trace"]
        def tri(key):
            c = seen[key]
            return f"{c.get('right', 0) + c.get('range', 0)} / {c.get('none', 0)} / {c.get('wrong', 0)}"
        line = next(line for line in self.readme.splitlines() if line.startswith("| 85 damaged files"))
        self.assertEqual([cell.strip() for cell in line.split("|")[2:6]],
                         [tri(k) for k in ("strict SQL", "program", "program + Nemotron 3.5 Super", "program + tolerant reader")])
        self.assertEqual(DEV["models"]["Nemotron 3.5 Super"]["repairs that gave a wrong answer"], 0)
        self.assertIn("adds 5 true answers and no new wrong answer", self.text)

    def test_ai(self):
        helper = evidence("ai-fresh.json")["models"]["Nemotron 3.5 Super"]
        self.assertEqual((helper["repairs that gave a true answer"], helper["repairs that gave a wrong answer"]), (11, 1))
        self.assertIn("11 repairs were right. One passed every check and was wrong", self.text)
        for name, said in (("llm-fresh.json", "It gave {} true answers and {} wrong ones. This program gave {} and {}."), ("llm-run.json", "it was {} and {} against {} and {}")):
            total = evidence(name)["total"]
            numbers = [n for m in ("LLM", "checked") for n in (total[m].get("right", 0) + total[m].get("range", 0), total[m]["wrong"])]
            self.assertIn(said.format(*numbers), self.text)

    def test_other_tests(self):
        row = next(row for row in NOW["speed"] if row["parcels"] == 1_000_000)
        middle = {m: median(run["seconds"] for run in row[m]) for m in METHODS}
        self.assertIn(f"{middle['checked']:.0f} seconds. Strict SQL checks: {middle['SQL checks']:.0f}. Ordinary report: {middle['ordinary']:.0f}", self.text)
        self.assertEqual(CRASH["kills"], CRASH["recovered"])
        self.assertIn(f"{CRASH['before the import finished']} kills landed before the import finished and {CRASH['file half changed']} left", self.text)
        self.assertIn(f"noticed {MUTANTS['caught']} of {MUTANTS['tried']}", self.text)

    def test_no_damage_is_never_refused(self):
        self.assertEqual([total(NOW["accuracy"], method, "right", "clean") for method in METHODS], [40] * 3)
        self.assertEqual([total(NOW["accuracy"], method, "none", "harmless") for method in METHODS], [0, 0, 0])

    def test_every_damage_was_measured(self):
        typo = "one random character changed"
        self.assertEqual(set(ONE), {*DAMAGE, *UNSEEN["unseen"], typo})
        self.assertEqual((set(TWO), set(THREE)), (set(UNSEEN["second"]), set(UNSEEN["third"])))
        self.assertEqual(set(NOW["accuracy"]), {*DAMAGE, typo, *(name for faults in UNSEEN.values() for name in faults)})


if __name__ == "__main__":
    unittest.main()

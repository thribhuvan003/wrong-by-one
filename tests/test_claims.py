"""The numbers shown to people must be the numbers that were measured."""
import json
import re
import unittest

from evaluation.benchmark import DAMAGE, METHODS, UNSEEN
from tests.helpers import ROOT


def evidence(name):
    return json.loads((ROOT / "evidence" / name).read_text("utf-8"))


ONE, TWO = evidence("first-run.json")["accuracy"], evidence("second-run.json")["accuracy"]  # each set's first run, kept as it was
NOW, CRASH = evidence("benchmark.json"), evidence("crash.json")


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

    def test_unseen_damage(self):
        one, two = answers(ONE, "unseen"), answers(TWO, "second")
        for true, none, wrong in one:
            self.assertIn(f'<i style="flex:{true}">{true:,}</i><i style="flex:{none}">{none:,}</i><i style="flex:{wrong}">{wrong:,}</i>', self.page)
            self.assertIn(f"{true:,} true answers, {none:,} with no number, {wrong:,} wrong", self.page)
        for counts, files in ((one, 2600), (two, 1400)):
            self.assertEqual([sum(row) for row in counts], [files] * 3)
            table = self.readme.split(f"{files:,} files |")[1].split("\n\n")[0].splitlines()
            for name, row in zip(("True answer", "No number", "Wrong number"), zip(*counts)):
                shown = next(line for line in table if line.startswith(f"| {name}")).replace("*", "").split("|")[2:5]
                self.assertEqual([cell.strip() for cell in shown], [f"{n:,} ({100 * n / files:.0f}%)" if n else "0" for n in row])

    def test_llm(self):
        total = evidence("llm-run.json")["total"]
        table = self.readme.split("| The same 40 files |")[1].split("\n\n")[0].splitlines()
        for name, keys in (("True answer", ("right", "range")), ("No number", ("none",)), ("Wrong number", ("wrong",))):
            shown = next(line for line in table if line.startswith(f"| {name}")).split("|")[2:6]
            self.assertEqual([int(cell) for cell in shown], [sum(total[m].get(k, 0) for k in keys) for m in (*METHODS, "LLM")])

    def test_todays_code_on_files_already_seen(self):
        table = self.readme.split("Today's code, files already seen |")[1].split("\n\n")[0].splitlines()
        now = answers(NOW["accuracy"], "unseen")[2], answers(NOW["accuracy"], "second")[2]
        for name, counts in zip(("True answer", "No number", "Wrong number"), zip(*now)):
            shown = next(line for line in table if line.startswith(f"| {name}")).split("|")[2:4]
            self.assertEqual([cell.strip() for cell in shown], [f"{n:,} ({100 * n / files:.0f}%)" if n else "0" for n, files in zip(counts, (2600, 1400))])

    def test_limits(self):
        self.assertEqual([total(ONE, method, "wrong", visible=False) for method in METHODS], [314] * 3)
        self.assertEqual([total(TWO, method, "wrong", "second", visible=False) for method in METHODS], [526] * 3)
        self.assertIn("526 of 600 in round two", self.readme)
        for text in (self.page, self.readme):
            self.assertIn("wrong on 314 of those 400 files", " ".join(text.split()))
        self.assertEqual([total(NOW["accuracy"], method, "right", "clean") for method in METHODS], [40] * 3)
        self.assertEqual([total(NOW["accuracy"], method, "none", "harmless") for method in METHODS], [0, 0, 0])

    def test_speed_and_crashes(self):
        row = next(row for row in NOW["speed"] if row["parcels"] == 1_000_000)
        seconds, memory = round(row["checked"]["seconds"]), round(row["checked"]["extra_mb"])
        self.assertRegex(" ".join(self.readme.split()), rf"{seconds} seconds.{{0,20}} {memory} MB")
        self.assertEqual((CRASH["kills"], CRASH["recovered"]), (1000, 1000))
        self.assertIn(f"{1000 - CRASH['already finished']} kills landed", self.readme)
        removed = len(re.findall(r"^caught ", (ROOT / "evidence" / "removed-checks.txt").read_text("utf-8"), re.M))
        self.assertIn(f"The tests noticed all {removed}", self.readme)

    def test_every_damage_was_measured(self):
        typo = "one random character changed"
        self.assertEqual(set(ONE), {*DAMAGE, *UNSEEN["unseen"], typo})
        self.assertEqual(set(TWO), set(UNSEEN["second"]))
        self.assertEqual(set(NOW["accuracy"]), {*DAMAGE, *UNSEEN["unseen"], *UNSEEN["second"], typo})


if __name__ == "__main__":
    unittest.main()

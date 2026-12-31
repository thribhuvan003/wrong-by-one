"""The public website cannot run Python, so its answers are saved ones. They must still be what the program says."""
import json
import re
import unittest
from html.parser import HTMLParser
from statistics import median

from evaluation import record_site, sql_checks
from evaluation.benchmark import METHODS
from feedcheck import importer as importer_module
from tests.helpers import ROOT
from tests.test_claims import CRASH, MUTANTS, NOW, evidence

FRESH, BIG = evidence("ai-fresh.json"), NOW["speed"][-1]
OUTCOMES = ("right", "range", "none", "wrong")
HOME, ENGINEERS = ((ROOT / "docs" / name).read_text("utf-8") for name in ("legacy-index.html", "legacy-engineers.html"))


class Words(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.hidden, self.text = 0, []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in ("script", "style", "title")

    def handle_endtag(self, tag):
        self.hidden -= tag in ("script", "style", "title")

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


def words(page):
    return " ".join(" ".join(Words(page).text).split())


def bar(name, exact, inside, none, wrong):
    """One bar as the page must draw it. Exact numbers and ranges are shown apart, because only one report gives ranges."""
    parts = [(kind, n) for kind, n in (("exact", exact), ("range", inside), ("none", none), ("wrong", wrong)) if n or kind != "range"]
    spoken = f"{name}: {exact:,} exact, {inside:,} ranges, {none:,} no number, {wrong:,} wrong"
    return f'aria-label="{spoken}">' + "".join(f'<i class="{kind}" style="flex-grow:{n}">{n:,}</i>' for kind, n in parts) + "</div>"


class Site(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.now = json.loads(json.dumps(record_site.record()))

    def test_saved_answers_are_what_the_program_says_today(self):
        self.assertEqual(record_site.saved(ENGINEERS), self.now, "run: python -m evaluation.record_site")

    def test_home_page_example(self):
        cases = {c["id"]: c for c in self.now["cases"]}
        whole, lost = cases["none"], cases["lost"]
        self.assertEqual([(c["plain"]["numerator"], c["plain"]["denominator"]) for c in (whole, lost)], [(1, 3), (1, 2)])
        self.assertEqual((whole["checked"]["display"], lost["checked"]["status"]), ("33.3%", "unavailable"))
        self.assertIn("Missing: L04", lost["checked"]["message"])
        for shown in ("33%", "1 of 3 on time", "50%", "1 of 2 on time", "No number"):
            self.assertIn(shown, words(HOME))
        self.assertIn(f"range instead: {self.now['many']['results'][2]['display']}", words(HOME))

    def test_home_page_stays_short(self):
        self.assertLessEqual(len(words(HOME).split()), 335)  # 250 for reading, the rest are labels in the example

    def test_home_page_results(self):
        seen, alone = FRESH["leaves a trace"], evidence("llm-fresh.json")["total"]
        helper = FRESH["models"]["Nemotron 3.5 Super"]
        self.assertIn(f"{seen['program']['wrong']}, not {seen['ordinary']['wrong']} wrong numbers", words(HOME))
        self.assertIn(f"The ordinary report gave {seen['ordinary']['wrong']}. Wrong by One declined to score {seen['program']['none']}", words(HOME))
        self.assertIn(f"on {seen['files']} damaged files", words(HOME))
        self.assertIn(f"{CRASH['before the import finished']} of {CRASH['recovered of those before it finished']} interrupted imports", words(HOME))
        self.assertIn(f"Claude gave {alone['LLM']['wrong']} wrong numbers, Wrong by One {alone['checked']['wrong']}", words(HOME))
        self.assertIn(f"AI fixed {helper['repairs that gave a true answer']} files and broke {helper['repairs that gave a wrong answer']}", words(HOME))
        self.assertIn(f"Ordinary code fixed {seen['program']['none'] - seen['program + tolerant reader']['none']} and broke none", words(HOME))
        self.assertEqual(seen["program"]["wrong"], seen["program + tolerant reader"]["wrong"])
        speed = {m: median(run["seconds"] for run in BIG[m]) for m in METHODS}
        self.assertIn(f"{speed['checked']:.0f} s to check a million records. The ordinary report took {speed['ordinary']:.0f}.", words(HOME))

    def test_code_facts(self):
        text, importer = words(ENGINEERS), (ROOT / "feedcheck" / "importer.py").read_text("utf-8")
        shown = re.search(r'id="missing-sql">(.*?)</pre>', ENGINEERS, re.S)[1]
        self.assertIn("".join(shown.split()), "".join(importer.split()))
        self.assertIn(f"{len(sql_checks.TESTS)} strict SQL checks", text)
        self.assertIn(f"Above {importer_module.UNRESOLVED_PERCENT}% in doubt", text)
        self.assertIn(f"{BIG['checked'][0]['disk_mb']:.0f} MB for one million parcels, against {BIG['SQL checks'][0]['disk_mb']:.0f} MB", text)
        self.assertIn(f"{len((ROOT / 'evaluation' / 'tolerant.py').read_text('utf-8').splitlines())} lines of ordinary code", text)

    def test_results(self):
        seen, alone = FRESH["leaves a trace"], evidence("llm-fresh.json")["total"]
        for name, key in (("Ordinary report", "ordinary"), ("Strict SQL, with ranges", "strict SQL"), ("Wrong by One", "program"),
                          ("Wrong by One + AI helper", "program + Nemotron 3.5 Super"), ("Wrong by One + more formats", "program + tolerant reader")):
            self.assertIn(bar(name, *(seen[key].get(k, 0) for k in OUTCOMES)), ENGINEERS)
        for name, key in (("Ordinary report", "ordinary"), ("Wrong by One", "checked"), ("Claude alone", "LLM")):
            self.assertIn(bar(name, *(alone[key].get(k, 0) for k in OUTCOMES)), ENGINEERS)
        self.assertIn("Development re-score, not held-out.", words(ENGINEERS))

    def test_other_measurements(self):
        text = words(ENGINEERS)
        for name, key in zip(("Ordinary report", "Strict SQL checks", "Wrong by One"), METHODS):
            seconds = [run["seconds"] for run in BIG[key]]
            sizes = " ".join(f"{median(run['seconds'] for run in row[key]):.1f} s" for row in NOW["speed"])
            self.assertIn(f"{name} {sizes} {min(seconds):.0f} to {max(seconds):.0f} s {median(run['extra_mb'] for run in BIG[key]):.0f} MB", text)
        self.assertIn(f"I killed the program {CRASH['kills']} times, {CRASH['before the import finished']} of them", text)
        self.assertIn(f"In {CRASH['file half changed']} cases", text)
        self.assertIn(f"made {MUTANTS['tried']} small mistakes in the code, one at a time. The tests noticed {MUTANTS['caught']}", text)


if __name__ == "__main__":
    unittest.main()

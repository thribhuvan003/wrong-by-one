import json, unittest
from pathlib import Path
from feedcheck.gate import check, run
EXAMPLES=json.loads((Path(__file__).parents[1]/"fixtures/gate/examples.json").read_text())
class Gate(unittest.TestCase):
    def test_four_examples(self):
        for e in EXAMPLES:
            with self.subTest(e=e["key"]):
                damaged=check(e["expected"],[r for r in e["rows"] if r[0]!=e["missing"]],e["kind"])
                self.assertIsNone(damaged["checked_sum"])
                self.assertEqual(damaged["counts"]["missing"],1)
                complete=check(e["expected"],e["rows"],e["kind"])
                self.assertEqual(complete["checked_sum"],sum(int(r[1]) for r in e["rows"]))
                self.assertEqual(complete["checked_count"],3)
    def test_duplicates(self):
        r=check(["a"],[["a","1"],["a","1"]],"rate")
        self.assertEqual((r["duplicates"],r["checked_sum"],r["checked_count"]),(1,1,1))
        self.assertIsNone(check(["a"],[["a","1"],["a","0"]],"rate")["checked_sum"])
    def test_invalid_and_unknown(self):
        for rows in ([["a","maybe"]],[["a","2"]],[["a","0"],["b","1"]],[["a","1","oops"]],[]):
            self.assertIsNone(check(["a"],rows,"rate")["checked_sum"])
    def test_expected_and_values(self):
        for ids in ([],["a","a"],["a ","b"]):
            self.assertIsNone(check(ids,[["a","1"]],"rate")["checked_sum"])
        self.assertEqual(check(["x"],[["x","999999999"]],"sum")["checked_sum"],999999999)
        self.assertIsNone(check(["x"],[["x","1000000000"]],"sum")["checked_sum"])
    def test_file_format(self):
        self.assertEqual(run("\ufeffid\r\na\r\n","id,value\r\na,1\r\n","rate")["checked_sum"],1)
        with self.assertRaises(ValueError):run("wrong\na","id,value\na,1","rate")
        self.assertIsNone(run("id\na","id,value\na,1,2","rate")["checked_sum"])
    def test_silent_damage_limit(self):
        self.assertEqual(check(["a"],[["a","0"]],"rate")["checked_sum"],0)
        # No independent evidence distinguishes a plausible changed value, or omission from both files.
        self.assertEqual(check(["a"],[["a","1"]],"rate")["checked_sum"],1)

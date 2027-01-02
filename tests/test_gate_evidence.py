"""Recompute the published gate evidence without rewriting it."""
from collections import Counter
import json
from pathlib import Path
import unittest

from evaluation.gate_eval import FAULTS, assess, cases, strict_sql
from feedcheck.gate import check

ROOT = Path(__file__).resolve().parents[1]


class GateEvidence(unittest.TestCase):
    def test_recompute_frozen_evidence(self):
        expected = json.loads((ROOT / "evidence/gate-v1.json").read_text())["cases_by_kind"]
        actual = {
            fault: {name: Counter() for name in ("ordinary", "strict_sql", "gate")}
            for fault in FAULTS
        }
        total = 0
        for domain, kind, fault, seed, ids, rows, truth in cases():
            result = check(ids, rows, kind)
            sql_pair = strict_sql(ids, rows, kind)
            gate_pair = (result["checked_sum"], result["checked_count"])
            self.assertEqual(gate_pair, sql_pair, (domain, fault, seed))
            pairs = {
                "ordinary": (result["plain_sum"], result["plain_count"]),
                "strict_sql": sql_pair,
                "gate": gate_pair,
            }
            for name, pair in pairs.items():
                actual[fault][name][assess(pair, truth, kind)] += 1
            total += 1
        self.assertEqual(total, 1600)
        self.assertEqual(actual, expected, "Recomputed outcomes disagree with published evidence")

    def test_evidence_is_bounded_but_counts_are_complete(self):
        ids = [f"R{i:03}" for i in range(100)]
        result = check(ids, [], "rate")
        self.assertEqual(result["counts"]["missing"], 100)
        self.assertEqual(len(result["evidence"]), 50)
        self.assertIsNone(result["checked_sum"])
        self.assertIsNone(result["checked_count"])


if __name__ == "__main__":
    unittest.main()

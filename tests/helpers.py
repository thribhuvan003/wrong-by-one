"""Shared test setup. Every temporary file stays inside the project's var/tmp."""
import json
import tempfile
import unittest
from pathlib import Path

from feedcheck import repair
from feedcheck.importer import run_import
from feedcheck.source import FixtureSource, load_l1
from feedcheck.store import connect

ROOT = Path(__file__).resolve().parent.parent
LABELS = json.loads((ROOT / "evaluation" / "labels" / "l1_visible.json").read_text("utf-8"))
DAY = LABELS["day"]
REVIEWER = "scripted-reviewer"  # tests only; a real decision comes from the owner


def source(edit=None):
    """L1, optionally with one edit applied to a private copy of the inputs."""
    data = load_l1()
    if edit:
        edit(data)
    return FixtureSource(data)


def items(data, revision, page):
    return data["pages"][revision][page]["body"]["items"]


class Case(unittest.TestCase):
    def setUp(self):
        tmp = ROOT / "var" / "tmp"
        tmp.mkdir(parents=True, exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=tmp)
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "t.db"
        self.db = connect(self.path)
        self.addCleanup(self.db.close)

    def rows(self, sql, *values):
        return [tuple(r) for r in self.db.execute(sql, values)]

    def count(self, table):
        return self.rows(f"SELECT count(*) FROM {table}")[0][0]

    def published(self):
        return [r for r, in self.rows("SELECT revision FROM run WHERE state = 'published' ORDER BY exported_at")]

    def run_import(self, revision, edit=None):
        return run_import(self.db, source(edit), revision)

    def approve_repair(self):
        """S1 published, S2 blocked by the renamed field, repair approved. Returns the blocked run."""
        self.run_import("S1")
        blocked = self.run_import("S2")
        proposal = repair.propose(self.db, source(), blocked["id"])
        repair.decide(self.db, source(), proposal["id"], proposal["digest"], "approve", REVIEWER)
        return blocked

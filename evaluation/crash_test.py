"""Kill the importer at random moments and look at what is left. python -m evaluation.crash_test [output.json]

Every kill starts from a database that already holds an earlier published file. SQLite is given very little memory, so it has to write
unfinished work into the database file, and a kill really leaves that file half changed. Half of the kills happen inside the program at
a random step, the other half come from outside at a random time. Then the earlier file must be untouched, the new one must be absent
or complete, and reading it again must give the right number. This ends a process. It does not cut the power.
"""
import hashlib
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from evaluation import benchmark
from feedcheck import importer
from feedcheck.report import report
from feedcheck.store import connect

ROOT = Path(__file__).resolve().parent.parent
KILLS, SHIPMENTS, CACHE_PAGES = 200, 5_000, 50
STAGES = {"_keep_list": "storing the carrier's list", "_read": "reading pages", "_compare": "comparing with the list",
          "_check_doubt": "judging", "_check_same_as_reviewed": "judging", "_check_not_published": "publishing"}
TABLES = ("run", "listed", "raw_page", "raw_row", "shipment", "unresolved", "novelty")


def child(folder, path, die_at):
    """Import; if die_at is set, stop dead at that step without any clean-up. Prints the stage reached or the number of steps."""
    stage, steps = "starting", 0

    def entering(name, function):
        def wrapped(*args):
            nonlocal stage
            stage = STAGES[name]
            return function(*args)
        return wrapped
    for name in STAGES:
        setattr(importer, name, entering(name, getattr(importer, name)))

    def step():
        nonlocal steps
        steps += 1
        if steps == die_at:
            print(stage, flush=True)
            os._exit(9)
    with closing(connect(path)) as db:
        db.execute(f"PRAGMA cache_size = {CACHE_PAGES}")
        db.set_progress_handler(step, 500)
        print("ready", flush=True)
        importer.run_import(db, benchmark.Folder(folder), "S1")
    print(steps, flush=True)


def start(folder, path, die_at=0):
    return subprocess.Popen([sys.executable, "-B", "-m", "evaluation.crash_test", "--child", str(folder), str(path), str(die_at)],
                            cwd=ROOT, stdout=subprocess.PIPE, text=True)


def earlier_file(path):
    """A published file of 5,000 parcels, stored under another name so that it cannot be mistaken for the new one."""
    with closing(connect(path)) as db:
        ids, unusable, pages, _ = benchmark.generate(random.Random("earlier"), SHIPMENTS)
        importer.run_import(db, benchmark.source(ids, unusable, pages), "S1")
        db.execute("UPDATE run SET revision = 'S0', exported_at = '2026-12-16T00:00:00Z'")


def stored(db, run_id):
    return [db.execute(f"SELECT * FROM {table} WHERE {'id' if table == 'run' else 'run_id'} = ? ORDER BY 1, 2, 3", (run_id,)).fetchall() for table in TABLES]


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def kill_once(folder, truth, before, number, steps, seconds):
    rng, path = random.Random(number), Path(folder) / f"kill{number}.db"
    shutil.copy(Path(folder) / "earlier.db", path)
    inside = number % 2 == 0
    process = start(folder, path, rng.randrange(1, steps) if inside else 0)
    if inside:
        stage = process.communicate()[0].split("\n")[1]
    else:
        process.stdout.readline()
        time.sleep(rng.uniform(0, seconds))
        process.kill()
        process.communicate()
        stage = "killed from outside"
    changed = fingerprint(path) != before["file"]  # looked at before anything opens it, because opening repairs it
    with closing(sqlite3.connect(path)) as db:
        sound = db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        kept = stored(db, 1) == before["rows"]
        new = [r for r, in db.execute("SELECT state FROM run WHERE id != 1")]
        rest = sum(db.execute(f"SELECT count(*) FROM {table} WHERE run_id != 1").fetchone()[0] for table in TABLES[1:])
    with closing(connect(path)) as db:
        importer.run_import(db, benchmark.Folder(folder), "S1")
    after = report(path, benchmark.Folder(folder), "2026-12-15")
    with closing(sqlite3.connect(path)) as db:
        kept = kept and stored(db, 1) == before["rows"]
    path.unlink()
    whole = new == ["published"] or not new and not rest
    good = sound and kept and whole and [after.get("numerator"), after.get("denominator")] == truth
    return {"stage": stage, "finished first": bool(new), "file half changed": changed and not new, "recovered": good}


def main(output=None):
    (ROOT / "var" / "tmp").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "var" / "tmp") as folder:
        benchmark.write_large(folder, SHIPMENTS)
        earlier, path = Path(folder) / "earlier.db", Path(folder) / "whole.db"
        earlier_file(earlier)
        with closing(sqlite3.connect(earlier)) as db:
            before = {"file": fingerprint(earlier), "rows": stored(db, 1)}
        shutil.copy(earlier, path)
        truth = json.loads((Path(folder) / "truth").read_text("utf-8"))
        began = time.perf_counter()
        steps = int(start(folder, path).communicate()[0].split("\n")[1])
        seconds = time.perf_counter() - began
        with ThreadPoolExecutor(5) as pool:
            results = list(pool.map(lambda n: kill_once(folder, truth, before, n, steps, seconds), range(2 * KILLS)))
    unfinished = [r for r in results if not r["finished first"]]
    table = {"kills": len(results), "before the import finished": len(unfinished), "file half changed": sum(r["file half changed"] for r in results),
             "recovered": sum(r["recovered"] for r in results), "recovered of those before it finished": sum(r["recovered"] for r in unfinished),
             "stages": dict(Counter(r["stage"] for r in results))}
    print(json.dumps(table, indent=1))
    if output:
        Path(output).write_text(json.dumps(table, indent=1) + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        main(*sys.argv[1:2])

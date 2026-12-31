"""Kill the importer at random moments and look at what is left. python -m evaluation.crash_test [output.json]

Half of the kills happen inside the program at a random step, so every stage is hit. The other half come from outside, at a random
time, the way a power cut or Task Manager would do it. After each one, the database must be exactly as it was before, or
complete, and reading the file again must give the right number.
"""
import json
import os
import random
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
KILLS, SHIPMENTS = 500, 5_000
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
        db.set_progress_handler(step, 500)
        print("ready", flush=True)
        importer.run_import(db, benchmark.Folder(folder), "S1")
    print(steps, flush=True)


def start(folder, path, die_at=0):
    return subprocess.Popen([sys.executable, "-B", "-m", "evaluation.crash_test", "--child", str(folder), str(path), str(die_at)],
                            cwd=ROOT, stdout=subprocess.PIPE, text=True)


def kill_once(folder, truth, number, steps, seconds):
    rng, path = random.Random(number), Path(folder) / f"kill{number}.db"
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
    with closing(sqlite3.connect(path)) as db:
        sound = db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        left = sum(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in TABLES)
        state = [s for s, in db.execute("SELECT state FROM run")]
    with closing(connect(path)) as db:
        importer.run_import(db, benchmark.Folder(folder), "S1")
    after = report(path, benchmark.Folder(folder), "2026-12-15")
    path.unlink()
    whole = left == 0 or state == ["published"]
    return stage, "finished first" if state else "undone", sound and whole and [after.get("numerator"), after.get("denominator")] == truth


def main(output=None):
    (ROOT / "var" / "tmp").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "var" / "tmp") as folder:
        benchmark.write_large(folder, SHIPMENTS)
        truth, path = json.loads((Path(folder) / "truth").read_text("utf-8")), Path(folder) / "whole.db"
        began = time.perf_counter()
        steps = int(start(folder, path).communicate()[0].split("\n")[1])
        seconds = time.perf_counter() - began
        with ThreadPoolExecutor(6) as pool:
            results = list(pool.map(lambda n: kill_once(folder, truth, n, steps, seconds), range(2 * KILLS)))
    table = {"kills": len(results), "recovered": sum(good for *_, good in results),
             "stages": dict(Counter(stage for stage, *_ in results)), "already finished": sum(what == "finished first" for _, what, _ in results)}
    print(json.dumps(table, indent=1))
    if output:
        Path(output).write_text(json.dumps(table, indent=1) + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        main(*sys.argv[1:2])

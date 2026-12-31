"""Damage many made-up files and compare what the reports show. python -m evaluation.benchmark [all|accuracy|third|speed] [output.json]

The right answer is fixed when a file is generated, before it is damaged, and never comes from any of the reports.
`unseen_damage*.py` and `sql_checks.py` were written by authors who had not seen this program. See contract.md.
"""
import ctypes
import json
import logging
import os
import random
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from evaluation import unseen_damage, unseen_damage_2, unseen_damage_3, unseen_damage_4, unseen_damage_5, unseen_damage_6
from evaluation.small_script import small_report
from evaluation.sql_checks import sql_checked_report
from evaluation.sql_range import sql_range_report
from feedcheck.importer import run_import
from feedcheck.plain import plain_report
from feedcheck.report import report
from feedcheck.source import FixtureSource, ImpatientSource, load_l1
from feedcheck.store import connect

ROOT = Path(__file__).resolve().parent.parent
DAY, EXPORTED = datetime(2026, 12, 15), "2026-12-17T00:00:00Z"
FILES_PER_DAMAGE, FILES_PER_UNSEEN, TYPOS = 40, 100, 400
METHODS = ("ordinary", "SQL checks", "checked")
ALL = (*METHODS, "small script", "SQL range")  # added later: 40 lines, and the strict checks with a range
TIMED = ALL[:4]
# Each set was written after the one before it had been used. The last two have two authors each, who did not see each other's work.
UNSEEN = {"unseen": unseen_damage.FAULTS, "second": unseen_damage_2.FAULTS, "third": unseen_damage_3.FAULTS | unseen_damage_4.FAULTS,
          "fresh": unseen_damage_5.FAULTS | unseen_damage_6.FAULTS}


def stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def generate(rng, shipments, page_size=50):
    """A clean file as (list of parcels, unusable parcels, pages) and its true on-time count for DAY."""
    items, unusable, on_time, promised = [], [], 0, 0
    for n in range(shipments):
        day = DAY + timedelta(days=rng.choice((-1, 0, 0, 0)))
        due = day + timedelta(minutes=rng.randrange(24 * 60))
        early = rng.random() < 0.8
        delivered = due - timedelta(minutes=rng.randrange(0, 300)) if early else due + timedelta(minutes=rng.randrange(1, 300))
        item = {"id": f"P{n:06}", "hub": rng.choice(("North", "South")), "due": stamp(due), "actual": stamp(delivered)}
        if n and rng.random() < 0.01:  # the carrier has said these have no usable time
            item["actual"] = "unknown"
            unusable.append(item["id"])
        elif day == DAY:
            promised, on_time = promised + 1, on_time + early
        items.append(item)
        if rng.random() < 0.01:
            items.append(dict(item))  # a harmless exact repeat
    chunks = [items[i:i + page_size] for i in range(0, len(items), page_size)]
    pages = [{"revision": "S1", "items": chunk, "next": f"c{n + 1}" if n + 1 < len(chunks) else None} for n, chunk in enumerate(chunks)]
    return sorted({i["id"] for i in items}), unusable, pages, (on_time, promised)


def source(ids, unusable, pages, kind=FixtureSource):
    data = load_l1()
    data["index"] = {"S1": {"revision": "S1", "exported_at": EXPORTED, "advertised_ids": ids, "permitted_reject_ids": unusable}}
    data["pages"] = {"S1": [{"cursor": f"c{n}" if n else None, "body": page} for n, page in enumerate(pages)]}
    return kind(data)


# Damage. Each takes the generator, the parcel list and the pages, and changes them in place.
def usable(rng, pages):
    """One parcel that has a real time, was promised on DAY, and was sent only once."""
    seen = Counter(i["id"] for p in pages for i in p["items"])
    return rng.choice([(p, i) for p in pages for i in p["items"]
                       if i["actual"] != "unknown" and i["due"].startswith("2026-12-15") and seen[i["id"]] == 1])


def lose_row(rng, ids, pages):
    page, item = usable(rng, pages)
    page["items"].remove(item)


def lose_page(rng, ids, pages):
    n = rng.randrange(len(pages) - 1)
    pages[n]["next"] = pages[n + 1]["next"]


def stop_early(rng, ids, pages):
    rng.choice(pages[:-1])["next"] = None


def loop(rng, ids, pages):
    pages[-1]["next"] = "c1"


def mixed(rng, ids, pages):
    rng.choice(pages)["revision"] = "S0"


def two_versions(rng, ids, pages):
    _, item = usable(rng, pages)
    pages[-1]["items"].append({**item, "actual": flipped(item)})


def flipped(item):
    """A plausible time on the other side of the deadline."""
    due = datetime.strptime(item["due"], "%Y-%m-%dT%H:%M:%SZ")
    return stamp(due + timedelta(minutes=45 if item["actual"] <= item["due"] else -45))


def rename(rng, ids, pages):
    for page in pages:
        for item in page["items"]:
            item["delivered_at"] = item.pop("actual")


def set_item(change):
    def damage(rng, ids, pages):
        _, item = usable(rng, pages)
        item.update(change(item))
    return damage


def drop_from_both(rng, ids, pages):
    page, item = usable(rng, pages)
    page["items"].remove(item)
    ids.remove(item["id"])


def new_field(rng, ids, pages):
    for page in pages:
        for item in page["items"]:
            item["weight_kg"] = 2


# name: (damage, group)
DAMAGE = {
    "no damage": (lambda *_: None, "clean"),
    "one parcel lost": (lose_row, "damaged"),
    "a middle page lost": (lose_page, "damaged"),
    "file stops early": (stop_early, "damaged"),
    "pages never end": (loop, "damaged"),
    "page from another export": (mixed, "damaged"),
    "parcel sent twice, two times": (two_versions, "damaged"),
    "parcel swapped for a stranger": (set_item(lambda i: {"id": "X" + i["id"][1:]}), "damaged"),
    "unreadable delivery time": (set_item(lambda i: {"actual": "about noon"}), "damaged"),
    "unreadable promise time": (set_item(lambda i: {"due": "15/12/2026"}), "damaged"),
    "delivery time after the export": (set_item(lambda i: {"actual": "2027-12-15T09:00:00Z"}), "damaged"),
    "delivery field renamed": (rename, "damaged"),
    "believable wrong time": (set_item(lambda i: {"actual": flipped(i)}), "undetectable"),
    "lost from the file and the list": (drop_from_both, "undetectable"),
    "harmless new field": (new_field, "harmless"),
}


def typo(rng, pages):
    """One random character of one page replaced by another, the least hand-picked damage here."""
    texts = [json.dumps(p) for p in pages]
    n = rng.randrange(len(texts))
    at = rng.randrange(len(texts[n]))
    new = rng.choice([c for c in map(chr, range(32, 127)) if c != texts[n][at]])
    texts[n] = texts[n][:at] + new + texts[n][at + 1:]
    return texts


def ordinary(files, path):
    result = plain_report(source(*files, ImpatientSource), "S1", "actual", "2026-12-15")
    return result["numerator"], result["denominator"]


def sql_checks(files, path):
    return tuple(sql_checked_report(source(*files), "S1", "2026-12-15", path))


def checked(files, path):
    with closing(connect(path)) as db:
        run_import(db, source(*files), "S1")
    result = report(path, source(*files), "2026-12-15")
    if result["status"] == "range":
        return result["low"], result["high"], "range"  # the lowest and highest share it can be
    return (result["numerator"], result["denominator"]) if result["status"] == "answer" else None


def sql_range(files, path):
    return sql_range_report(source(*files), "S1", "2026-12-15", path)


def small_script(files, path):
    return small_report(source(*files, ImpatientSource), "S1", "2026-12-15")


REPORTS = dict(zip(ALL, (ordinary, sql_checks, checked, small_script, sql_range)))


def outcome(method, files, truth, folder):
    path = Path(folder) / f"{os.getpid()}-{time.perf_counter_ns()}.db"
    try:
        shown = REPORTS[method](files, path)
    except Exception:  # a failed check or a crash: either way no number was shown
        if method == "checked":
            raise  # this program should block, never crash
        shown = None
    finally:
        path.unlink(missing_ok=True)
    if shown is None:
        return "none", None
    if len(shown) == 3:
        return "range" if shown[0] <= truth[0] / truth[1] <= shown[1] else "wrong", 100 * (shown[1] - shown[0])
    return "right" if shown == truth else "wrong", None


def try_damage(folder, group, name):
    """Counts of right, range (the true rate is inside it), none and wrong for each report.

    `needless` counts the files a report refused although simply counting the rows would have given the right answer."""
    logging.disable()
    widths, counts, needless, total = [], {m: Counter() for m in ALL}, Counter(), FILES_PER_UNSEEN if group in UNSEEN else TYPOS if group == "random" else FILES_PER_DAMAGE
    for seed in range(total):
        rng = random.Random(f"{name}/{seed}")
        ids, unusable, pages, truth = generate(rng, 400 if group in UNSEEN else 200)
        if group in UNSEEN:
            pages = UNSEEN[group][name][0](rng, ids, unusable, pages) or pages
        elif group == "random":
            pages = typo(rng, pages)
        else:
            DAMAGE[name][0](rng, ids, pages)
        for method in ALL:
            result, width = outcome(method, (ids, unusable, pages), truth, folder)
            plain = result if method == "ordinary" else plain
            counts[method][result] += 1
            needless[method] += result == "none" and plain == "right"
            widths += [round(width, 2)] if width is not None and method == "checked" else []
    visible = UNSEEN[group][name][1] if group in UNSEEN else group != "undetectable"
    return {"group": group, "visible": visible, "files": total, "range_widths": sorted(widths), "needless": dict(needless), **{m: dict(c) for m, c in counts.items()}}


def accuracy(folder, only=None):
    jobs = [("random", "one random character changed"), *((group, name) for group, faults in UNSEEN.items() for name in faults),
            *((group, name) for name, (_, group) in DAMAGE.items())]
    jobs = [job for job in jobs if only in (None, job[0])]
    with ProcessPoolExecutor(4) as pool:
        rows = pool.map(try_damage, [folder] * len(jobs), *zip(*jobs))
        return {name: row for (_, name), row in zip(jobs, rows)}


class Folder(FixtureSource):
    """A large export on disk, one page to a file, so that the source itself uses almost no memory."""
    def __init__(self, folder):
        super().__init__(load_l1())
        self.folder = Path(folder)
        self._data["docs"]["active"]["S1"] = ["D1.transport", "D1.delivery"]

    def index(self, revision):
        def lines(name):
            with open(self.folder / name, encoding="utf-8") as file:
                yield from (line.rstrip("\n") for line in file)
        return {"revision": "S1", "exported_at": EXPORTED, "advertised_ids": lines("ids"), "permitted_reject_ids": lines("unusable")}

    def page(self, revision, cursor):
        return (self.folder / (cursor or "c0")).read_text("utf-8")


def write_large(folder, shipments):
    ids, unusable, pages, truth = generate(random.Random(1), shipments, 1_000)
    for n, page in enumerate(pages):
        (Path(folder) / f"c{n}").write_text(json.dumps(page), "utf-8")
    (Path(folder) / "ids").write_text("\n".join(ids), "utf-8")
    (Path(folder) / "unusable").write_text("\n".join(unusable), "utf-8")
    (Path(folder) / "truth").write_text(json.dumps(truth), "utf-8")


def one_speed_run(method, folder):
    """Runs in its own process so peak memory belongs to one method at one size."""
    global source
    source, large, path = lambda *_: large, Folder(folder), Path(folder) / f"{method}.db"
    path.unlink(missing_ok=True)  # left behind if an earlier run was stopped
    before, start, cpu = peak_mb(), time.perf_counter(), time.process_time()
    shown = REPORTS[method](((), (), ()), path)
    took, busy = time.perf_counter() - start, time.process_time() - cpu
    assert list(shown) == json.loads((Path(folder) / "truth").read_text("utf-8"))
    disk = path.stat().st_size / 2 ** 20 if path.exists() else 0
    path.unlink(missing_ok=True)
    print(json.dumps({"seconds": took, "cpu": busy, "extra_mb": peak_mb() - before, "peak_mb": peak_mb(), "disk_mb": disk}))


def peak_mb():
    """Peak working set of this process, from Windows."""
    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong), *((n, ctypes.c_size_t) for n in ("peak", "b", "c", "d", "e", "f", "g", "h"))]
    counters = Counters(cb=ctypes.sizeof(Counters))
    kernel = ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.K32GetProcessMemoryInfo(ctypes.c_void_p(kernel.GetCurrentProcess()), ctypes.byref(counters), counters.cb)
    return counters.peak / 2 ** 20


def speed(sizes=(10_000, 100_000, 1_000_000), repeats=5):
    """The reports take turns in a shuffled order, so a slow minute on the computer does not fall on one of them. Every run is kept."""
    table, order = [], random.Random("turns")
    for shipments in sizes:
        with tempfile.TemporaryDirectory(dir=ROOT / "var" / "tmp") as folder:
            subprocess.run([sys.executable, "-B", "-m", "evaluation.benchmark", "--write", folder, str(shipments)], cwd=ROOT, check=True)
            row = {"parcels": shipments, **{method: [] for method in TIMED}}
            for _ in range(repeats):
                for method in order.sample(TIMED, len(TIMED)):
                    run = json.loads(subprocess.run([sys.executable, "-B", "-m", "evaluation.benchmark", "--speed", method, folder],
                                                    cwd=ROOT, check=True, capture_output=True, text=True).stdout)
                    row[method].append({k: round(v, 2) for k, v in run.items()})
            table.append(row)
            print(shipments, {m: statistics.median(r["seconds"] for r in row[m]) for m in TIMED}, flush=True)
    return table


def show(table):
    print(f"{'right / range / none / WRONG':46}{'files':>6}" + "".join(f"{m:>22}" for m in ALL))
    for name, row in table.items():
        cells = "".join(f"{' / '.join(str(row[m].get(k, 0)) for k in ('right', 'range', 'none', 'wrong')):>22}" for m in ALL)
        print(f"{row['group'][:6]:7}{name[:36]:37}{'' if row['visible'] else '*':2}{row['files']:>6}{cells}")
    print("* nothing in the file or the lists could reveal this")


def main(part="all", output=None):
    (ROOT / "var" / "tmp").mkdir(parents=True, exist_ok=True)
    result = json.loads(Path(output).read_text("utf-8")) if output and Path(output).exists() else {}
    if part in ("all", "accuracy", "third"):
        with tempfile.TemporaryDirectory(dir=ROOT / "var" / "tmp") as folder:
            result["accuracy"] = accuracy(folder, "third" if part == "third" else None)
        show(result["accuracy"])
    if part in ("all", "speed"):
        result["speed"] = speed()
        result["speed on"] = {"python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version, "date": time.strftime("%Y-%m-%d")}
    if output:
        Path(output).write_text(json.dumps(result, indent=1) + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--speed"]:
        one_speed_run(*sys.argv[2:4])
    elif sys.argv[1:2] == ["--write"]:
        write_large(sys.argv[2], int(sys.argv[3]))
    else:
        main(*sys.argv[1:3])

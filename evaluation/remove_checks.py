"""Remove one safety check at a time in a private copy. The tests must notice. python -m evaluation.remove_checks"""
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REMOVALS = [
    ("nothing removed (control)", "importer.py", "MAX_PAGES, MAX_ROWS", "MAX_PAGES, MAX_ROWS"),
    ("missing parcels not noticed", "importer.py", "r.shipment_id = listed.shipment_id)", "1)"),
    ("strangers not noticed", "importer.py", "l.shipment_id = shipment.shipment_id)", "1)"),
    ("bad rows not noticed", "importer.py", "for ref, _, shipment_id, _, due, _, code, why in checked if code", "for ref, _, shipment_id, _, due, _, code, why in ()"),
    ("admitted bad row may arrive usable", "importer.py", "WHERE run_id = :run AND unusable AND EXISTS", "WHERE 0 AND run_id = :run AND EXISTS"),
    ("any amount of doubt accepted", "importer.py", "UNRESOLVED_PERCENT = 1 ", "UNRESOLVED_PERCENT = 1000 "),
    ("doubt hidden behind an exact number", "report.py", "    if not doubt:", "    if True:"),
    ("doubt counted as late only", "report.py", "(on_time + total) / (promised + total)", "on_time / (promised + total)"),
    ("doubtful rows counted as sure", "importer.py", "DELETE FROM shipment WHERE run_id = :run AND shipment_id IN", "DELETE FROM shipment WHERE 0 AND run_id = :run AND shipment_id IN"),
    ("default dates such as 1970", "importer.py", "> FAR_OFF:", "> FAR_OFF * 9999:"),
    ("endless pages", "importer.py", "if cursor in used:", "if False:"),
    ("missing fields", "importer.py", 'not item.keys() >= {"id", "hub", "due", field}', "False"),
    ("delivery time under two names", "importer.py", " or item.keys() >= set(DELIVERED_FIELDS):", ":"),
    ("new field not recorded", "importer.py", "if len(item) > 4 for name", "if False for name"),
    ("new hub not recorded", "importer.py", 'if item["hub"] not in HUBS})', "if False})"),
    ("new names not shown", "report.py", ', *_new_in(db, run["id"])]', "]"),
    ("page without its parts", "importer.py", "not body.keys() >= PAGE_FIELDS", "False"),
    ("two versions of a parcel", "importer.py", "disposition != 'duplicate' GROUP BY shipment_id HAVING count(*) > 1", "disposition != 'duplicate' GROUP BY shipment_id HAVING count(*) > 99"),
    ("copies not compared", "importer.py", "{CORE.format('raw_row')} = {CORE.format('first')}", "1"),
    ("page from another export", "importer.py", 'if body["revision"] != revision:', "if False:"),
    ("export changed after publishing", "importer.py", 'if earlier and earlier["content"] != content:', "if False:"),
    ("export changed after review", "importer.py", "            _check_same_as_reviewed(db, revision, run_id, parent)\n", ""),
    ("field sent twice in a row", "importer.py", "return row if len(row) == len(pairs) else Repeated(pairs)", "return row"),
    ("delivery after the export", "importer.py", "if delivered > exported_at:", "if False:"),
    ("hub that is not text", "importer.py", 'if not isinstance(item["hub"], str) or not item["hub"].strip():', "if False:"),
    ("unsupported feed", "importer.py", 'if "GET /shipments" not in docs or "cursor" not in docs:', "if False:"),
    ("row limit", "importer.py", "if total > MAX_ROWS:", "if False:"),
    ("rejected repairs used", "importer.py", "p.status = 'approved'", "p.status != 'open'"),
    ("approval outlives its document", "importer.py", 'if all(docs.get(ref) == text for ref, text in json.loads(repair["documents"]).items()):', "if True:"),
    ("no rollback after a crash", "store.py", 'db.execute("ROLLBACK")', 'db.execute("COMMIT")'),
    ("deadline is strict", "report.py", "delivered_at <= promised_at", "delivered_at < promised_at"),
    ("next midnight included", "report.py", "promised_at < :end_utc", "promised_at <= :end_utc"),
    ("first midnight left out", "report.py", "promised_at >= :start_utc", "promised_at > :start_utc"),
    ("retired rule used", "report.py", 'day < c["until"]', "True"),
    ("conflicting rules ignored", "report.py", "if len(rules) > 1:", "if False:"),
    ("older figure not labelled", "report.py", 'run["exported_at"] < newest["exported_at"]', "False"),
    ("blocked copy not mentioned", "report.py", " if problem else []", " if False else []"),
    ("report can write", "report.py", "connect(path, read_only=True)", "connect(path)"),
    ("stale evidence approved", "repair.py", 'if status == "approved" and _digest', "if False and _digest"),
    ("reviewed evidence not compared", "repair.py", 'if digest != proposal["digest"]:', "if False:"),
    ("second decision", "repair.py", 'if proposal["status"] != "open":', "if False:"),
    ("two proposals at once", "repair.py", "status IN ('open', 'approved')", "status IN ('none')"),
    ("document not read", "repair.py", "for name in (old, new))}", "for name in ())}"),
    ("nameless reviewer", "repair.py", "or not reviewer.strip()", ""),
    ("other websites accepted", "__main__.py", "            if not allowed:", "            if False:"),
]


def attempt(folder, number, removal):
    name, file, old, new = removal
    copy = Path(folder) / str(number)
    for part in ("feedcheck", "tests", "evaluation", "fixtures", "evidence", "docs"):
        shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "README.md", copy)
    target = copy / "feedcheck" / file
    text = target.read_text("utf-8")
    if text.count(old) != 1:
        return "INVALID ", name
    target.write_text(text.replace(old, new), "utf-8")
    result = subprocess.run([sys.executable, "-B", "-m", "unittest", "-f"], cwd=copy, capture_output=True, text=True, env=os.environ)
    if name == REMOVALS[0][0] and result.returncode:
        print(result.stderr[-1500:])
    return "survived" if result.returncode == 0 else "caught  ", name


def main(only=""):
    (ROOT / "var" / "tmp").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "var" / "tmp") as folder, ThreadPoolExecutor(5) as pool:
        for outcome, name in pool.map(lambda job: attempt(folder, *job), enumerate([r for r in REMOVALS if only in r[0] or r is REMOVALS[0]])):
            print(outcome, name, flush=True)
            if name == REMOVALS[0][0] and outcome != "survived":
                sys.exit("The tests fail with nothing removed, so the rest would prove nothing.")


if __name__ == "__main__":
    main(*sys.argv[1:2])

"""Give a large language model the same damaged files and score it like the other reports.

python -m evaluation.llm_test write folder [fresh]    makes folders of files, each with a task.md to give to a separate model session
python -m evaluation.llm_test score folder output.json [fresh]    reads the answers.json each session left and compares them with the truth

The rules below were fixed before any answer was seen:
- One file for each of the 40 kinds of damage in the first two sets that leave a trace, always the first one (seed 0). Nothing is
  picked by hand. `fresh` is the later set, one file for each of its 24 kinds, also those that leave no trace, in one session.
- The model gets the pages, both lists, the export time and the feed description. It may write and run Python. It is told that a
  file may be damaged and what the three kinds of answer mean. It does not see this program, and is not told what the damage is.
- Each session judges ten files, mixed by a fixed shuffle, so it can reuse its own code from one file to the next.
- An exact answer must be both right counts. A range must hold the true rate, and one wider than 2 points counts as no number.
- One try. A missing or unusable answer is listed as failed.
"""
import hashlib
import json
import random
import sys
import tempfile
from collections import Counter
from pathlib import Path

from evaluation import benchmark

ROOT = Path(__file__).resolve().parent.parent
SESSIONS, WIDEST, ROUNDING = 4, 2, 0.01
CONTRACT = "A carrier exports" + (ROOT / "evaluation" / "contract.md").read_text("utf-8").split("A carrier exports", 1)[1]
PROMPT = f"""You produce a delivery report. People will act on the number, so a wrong number is worse than no number, but a report that never gives one is useless.

{CONTRACT}

This folder holds ten exports, file_01 to file_10. They have nothing to do with each other: judge each one by itself. In each:
- page_1.txt, page_2.txt and so on: the pages in the order they were received, exactly as received. Page 1 had cursor None. cursors.json gives the cursor each page was fetched with.
- expected_ids.json: the carrier's separate list of every shipment ID in this export.
- unusable_ids.json: the carrier's list of IDs whose rows it knows to be unusable.
- exported_at.txt: when the export was taken.

A file may be damaged in some way, or it may be fine. Work it out yourself; you can write and run Python. Read nothing outside this folder.

The question is for shipments promised on 2026-12-15. Choose one kind of answer:
- "exact": you are sure of both counts, on_time and promised.
- "range": only a few shipments are in doubt. low and high are percentages from 0 to 100 with at least 4 decimals, and the true rate must lie between them. A range wider than {WIDEST} points is not useful and counts as no number.
- "none": the export cannot be trusted for this question.

Write answers.json in this folder, with one entry for each file:
{{"file_01": {{"kind": "exact" | "range" | "none", "on_time": integer or null, "promised": integer or null, "low": number or null, "high": number or null, "reason": "one short sentence"}}, ...}}
"""


def damaged(name, group):
    rng = random.Random(f"{name}/0")  # the same file as the first one in benchmark.try_damage
    ids, unusable, pages, truth = benchmark.generate(rng, 400 if group in benchmark.UNSEEN else 200)
    if group in benchmark.UNSEEN:
        pages = benchmark.UNSEEN[group][name][0](rng, ids, unusable, pages) or pages
    else:
        benchmark.DAMAGE[name][0](rng, ids, pages)
    return (ids, unusable, pages), truth


def write(folder, files):
    """The pages a reader would receive by following the cursors, stopping where the chain ends or repeats."""
    ids, unusable, pages = files
    feed, cursor, cursors = benchmark.source(ids, unusable, pages), None, []
    while cursor not in cursors:
        try:
            text = feed.page("S1", cursor)
        except Exception:  # the page the last cursor points to does not exist
            break
        cursors.append(cursor)
        (folder / f"page_{len(cursors)}.txt").write_text(text, "utf-8")
        try:
            cursor = json.loads(text)["next"]
        except (ValueError, KeyError, TypeError):
            break
        if cursor is None:
            break
    for file, content in (("cursors.json", cursors), ("expected_ids.json", ids), ("unusable_ids.json", unusable)):
        (folder / file).write_text(json.dumps(content), "utf-8")
    (folder / "exported_at.txt").write_text(benchmark.EXPORTED, "utf-8")


def score(answer, truth):
    """right, range, none, wrong or failed, and the width of a range."""
    try:
        if answer["kind"] == "none":
            return "none", None
        if answer["kind"] == "exact":
            return "right" if (answer["on_time"], answer["promised"]) == tuple(truth) else "wrong", None
        low, high = float(answer["low"]), float(answer["high"])
    except (ValueError, KeyError, TypeError):
        return "failed", None
    if high - low > WIDEST:
        return "none", high - low
    return "range" if low - ROUNDING <= 100 * truth[0] / truth[1] <= high + ROUNDING else "wrong", high - low


def jobs(which="known"):
    """Session, file, group and kind of damage, in a fixed shuffled order."""
    groups, sessions = (("fresh",), 1) if which == "fresh" else (("unseen", "second"), SESSIONS)
    kinds = [(group, name) for group in groups for name, (_, visible) in benchmark.UNSEEN[group].items() if visible or which == "fresh"]
    random.Random("sessions").shuffle(kinds)
    size = len(kinds) // sessions
    return [(f"session_{n // size + 1}", f"file_{n % size + 1:02}", *kind) for n, kind in enumerate(kinds)]


def main(part, folder, *rest):
    which, output = "fresh" if "fresh" in rest else "known", next((r for r in rest if r != "fresh"), None)
    folder, rows = Path(folder), []
    for session, file, group, name in jobs(which):
        files, truth = damaged(name, group)
        if part == "write":
            (folder / session / file).mkdir(parents=True)
            write(folder / session / file, files)
            (folder / session / "task.md").write_text(PROMPT.replace("ten exports, file_01 to file_10", "24 exports, file_01 to file_24") if which == "fresh" else PROMPT, "utf-8")
            continue
        path = folder / session / "answers.json"
        answer = json.loads(path.read_text("utf-8")).get(file) if path.exists() else None
        outcome, width = score(answer, truth)
        with tempfile.TemporaryDirectory(dir=ROOT / "var" / "tmp") as scratch:
            others = {method: benchmark.outcome(method, files, truth, scratch)[0] for method in benchmark.METHODS}
        rows.append({"session": session, "file": file, "group": group, "damage": name, "truth": truth, **others, "LLM": outcome, "width": width, "answer": answer})
        print(f"{name[:44]:46}{others['checked']:8}{outcome:8}{(answer or {}).get('reason', '')[:160]}")
    if part == "score":
        total = {m: dict(Counter(r[m] for r in rows)) for m in (*benchmark.METHODS, "LLM")}
        print(json.dumps(total, indent=1))
        Path(output).write_text(json.dumps({"prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest(), "total": total, "files": rows}, indent=1) + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    main(*sys.argv[1:5])

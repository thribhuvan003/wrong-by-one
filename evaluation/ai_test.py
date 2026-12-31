"""Does an AI helper make the checked report better? python -m evaluation.ai_test run|score known|fresh [output.json]

`run` asks the models and needs NVIDIA_API_KEY. `score` uses only the replies saved in evidence/ai-replies.jsonl.
Every report follows one policy: an exact pair of counts must be right, a range must hold the true rate, and a range wider than
2 points counts as no number. That limit was fixed for the first test with a language model, before any answer was seen.
"""
import json
import logging
import random
import sys
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from evaluation import ai_repair, benchmark
from evaluation.sql_range import sql_range_report
from evaluation.tolerant import tolerant_pages
from feedcheck import importer
from feedcheck.report import report
from feedcheck.store import connect

ROOT = Path(__file__).resolve().parent.parent
SAVED = ROOT / "evidence" / "ai-replies.jsonl"
WIDEST, DAY = 0.02, "2026-12-15"
MODELS = {"Kimi K3.1 Pro": "moonshotai/kimi-k3.1-pro", "Nemotron 3.5 Super": "nvidia/nemotron-3.5-super-vl-120b-a12b",
          "MiniMax M3.1 Flash": "minimaxai/minimax-m3.1-flash", "Nemotron Bolt": "nvidia/nemotron-3.5-bolt-e4b"}
SEEDS = {"known": 1, "fresh": 5}  # files for each kind of damage


def cases(which):
    groups = ("unseen", "second", "third") if which == "known" else ("fresh",)
    for group in groups:
        for name, (damage, visible) in benchmark.UNSEEN[group].items():
            for seed in range(SEEDS[which]):
                rng = random.Random(f"{name}/{seed}")
                ids, unusable, pages, truth = benchmark.generate(rng, 400)
                pages = damage(rng, ids, unusable, pages) or pages
                yield {"key": f"{name}/{seed}", "group": group, "damage": name, "visible": visible, "files": (ids, unusable, pages), "truth": truth}


def narrow(shown):
    return None if shown and len(shown) == 3 and shown[1] - shown[0] > WIDEST else shown


def program(files, folder):
    """The unchanged program. Only its limit on doubt is opened to the shared 2 points. Returns the figure and what it said."""
    path = Path(folder) / f"{random.randrange(10 ** 12)}.db"
    with closing(connect(path)) as db:
        importer.run_import(db, benchmark.source(*files), "S1")
    result = report(path, benchmark.source(*files), DAY)
    path.unlink()
    if result["status"] == "range":
        shown, said = narrow((result["low"], result["high"], "range")), f"In doubt: {result['doubtful']} parcels, for example {result['doubt'][0]['why']}."
    elif result["status"] == "answer":
        shown, said = (result["numerator"], result["denominator"]), "Nothing is in doubt."
    else:
        shown, said = None, result["message"][:600]
    new_field = "New field" in (result.get("warning") or "")
    return shown, ("It counted the file. " if shown else "It refused to give a number. ") + said + " " + (result.get("warning") or ""), new_field


def attempt(function, *args):
    try:
        return narrow(function(*args))
    except Exception:
        return None


def judge(shown, truth):
    if shown is None:
        return "none"
    if len(shown) == 3:
        return "range" if shown[0] <= truth[0] / truth[1] <= shown[1] else "wrong"
    return "right" if tuple(shown) == tuple(truth) else "wrong"


def helped(form, files, before, folder):
    """The figure after following the model's form, and what happened to its proposal."""
    if form is None:
        return before, "unusable reply"
    if form["decision"] == "stop":
        return None, "stop"
    if form["decision"] == "leave" or before is not None:
        return before, "leave"
    ids, unusable, _ = files
    try:
        pages, touched = ai_repair.apply(form, ai_repair.read_pages(benchmark.source(*files)))
        after = program((ids, unusable, pages), folder)[0] if touched else None
    except (AttributeError, TypeError, KeyError, ValueError):
        return before, "unusable form"
    return after, "repair passed the checks" if after else "repair failed the checks"


def main(part, which, output=None):
    logging.disable()
    importer.UNRESOLVED_PERCENT = 5  # the 2 point limit decides instead, for every report alike
    rows, asked = [], []
    names = MODELS if which == "known" else json.loads((ROOT / "evidence" / "ai-known.json").read_text("utf-8"))["chosen"]
    with tempfile.TemporaryDirectory(dir=ROOT / "var" / "tmp") as folder:
        for case in cases(which):
            files, truth = case["files"], case["truth"]
            shown, said, new_field = program(files, folder)
            sql = Path(folder) / f"{len(rows)}.sql"
            tolerant = attempt(lambda: program((files[0], files[1], tolerant_pages(ai_repair.read_pages(benchmark.source(*files)))), folder)[0])
            row = {k: case[k] for k in ("key", "group", "damage", "visible", "truth")} | {
                "ordinary": judge(attempt(benchmark.ordinary, files, None), truth),
                "strict SQL": judge(attempt(sql_range_report, benchmark.source(*files), "S1", DAY, sql, 0.05), truth),
                "program": judge(shown, truth), "program + tolerant reader": judge(tolerant, truth), "asks AI": shown is None or new_field}
            rows.append((row, files, shown, said))
            if row["asks AI"]:
                pages = ai_repair.read_pages(benchmark.source(*files))
                asked.append((case["key"], ai_repair.PROMPT.format(contract=ai_repair.CONTRACT, said=said, summary=ai_repair.summarise(files, benchmark.EXPORTED, pages))))
        print(f"{len(rows)} files, {len(asked)} need the helper", flush=True)
        models = {label: ai_repair.Model(MODELS[label], SAVED, live=part == "run") for label in names}
        if part == "run":
            pools = {label: ThreadPoolExecutor(4) for label in models}  # a pool each, so a slow model does not hold up the others
            waiting = [pools[label].submit(models[label].ask, prompt, key) for key, prompt in asked for label in models]
            for job in waiting:
                job.result()
        for row, files, shown, _ in rows:
            row["helper"] = {}
            for label, model in models.items():
                if not row["asks AI"]:
                    row[f"program + {label}"] = row["program"]
                    continue
                reply = model.replies.get((model.name, row["key"]), {"text": None, "error": "none saved"})
                form = ai_repair.parse_reply(reply["text"])
                after, event = helped(form, files, shown, folder)
                row[f"program + {label}"] = judge(after, row["truth"])
                row["helper"][label] = {"event": event if reply["text"] else f"no reply ({reply['error']})", "form": form}
    rows = [row for row, *_ in rows]
    methods = ["ordinary", "strict SQL", "program", "program + tolerant reader", *(f"program + {label}" for label in names)]
    result = {"files": len(rows), "asks AI": sum(r["asks AI"] for r in rows)}
    for visible in (True, False):
        chosen = [r for r in rows if r["visible"] == visible]
        result["leaves a trace" if visible else "leaves no trace"] = {"files": len(chosen), **{m: dict(Counter(r[m] for r in chosen)) for m in methods}}
    result["models"] = {}
    for label in names:
        replies = [model for (name, key), model in models[label].replies.items() if name == MODELS[label] and key in {r["key"] for r in rows}]
        good = sorted(r["seconds"] for r in replies if r["text"])
        result["models"][label] = {
            "events": dict(Counter(r["helper"][label]["event"] for r in rows if label in r["helper"])),
            "repairs that gave a true answer": sum(r["helper"][label]["event"] == "repair passed the checks" and r[f"program + {label}"] in ("right", "range") for r in rows if label in r["helper"]),
            "repairs that gave a wrong answer": sum(r["helper"][label]["event"] == "repair passed the checks" and r[f"program + {label}"] == "wrong" for r in rows if label in r["helper"]),
            "tokens in": sum(r["tokens_in"] for r in replies), "tokens out": sum(r["tokens_out"] for r in replies),
            "middle seconds": good[len(good) // 2] if good else None, "slowest seconds": good[-1] if good else None}
    print(json.dumps(result, indent=1))
    if output:
        result["rows"] = rows
        Path(output).write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    main(*sys.argv[1:4])

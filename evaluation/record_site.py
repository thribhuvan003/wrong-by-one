"""Save the real program's answers into the website, which cannot run Python: python -m evaluation.record_site"""
import json
import re
import tempfile
from contextlib import closing
from pathlib import Path

from feedcheck import repair, scenarios
from feedcheck.__main__ import DAY, Story, many
from feedcheck.importer import run_import
from feedcheck.plain import QUERY
from feedcheck.report import report
from feedcheck.store import connect

PAGE = Path(__file__).resolve().parent.parent / "docs" / "legacy-engineers.html"
BLOCK = re.compile(r'(<script type="application/json" id="recorded">\n)(.*?)(\n</script>)', re.S)
REVIEWER = "A. Reviewer"
LABELS = {"none": "Nothing wrong", "lost": "Missing parcel", "twice": "Two different times", "stranger": "Swapped parcel", "garbled": "Unreadable time",
          "loop": "Endless pages", "renamed": "Renamed field", "silent": "Renamed, no notice", "both": "Missing from both"}


class BothMissing(Story):
    """L04 is gone from the file and from the company's list, so nothing is left to notice it with."""

    def source(self):
        source = super().source()
        source.index("S2")["advertised_ids"].remove("L04")
        return source


def _answer(checked):
    keep = "status code display message sql parameters reviewer delivered_field".split()
    return {**{k: checked[k] for k in keep if checked.get(k) is not None},
            "rows": [{k: r[k] for k in ("shipment_id", "promised_at", "delivered_at", "ref", "on_time")} for r in checked.get("rows", [])]}


def _case(story, name, label, preset):
    story.send(preset["pages"], preset["notice"])
    state = story.state()
    run = state["runs"][0]
    return {"id": name, "label": label, "plain": {k: state["plain"][k] for k in ("numerator", "denominator", "display", "error") if k in state["plain"]},
            "file": [[f"S2/p{number}/{n}", item] for number, page in enumerate(preset["pages"], 1) for n, item in enumerate(json.loads(page)["items"])],
            "list": run["inventory"]["advertised_ids"], "unusable": run["inventory"]["permitted_reject_ids"], "checked": _answer(state["checked"])}


def _refusal(action):
    try:
        action()
    except repair.Refused as error:
        return {"code": error.code, "message": str(error)}


def _repair(db, story, presets):
    """Every way the renamed field can go: approved, rejected, or the notice is withdrawn before anyone approves."""
    def draft(name):
        story.send(presets[name]["pages"], presets[name]["notice"])
        return repair.propose(db, story.source(), db.execute("SELECT max(id) FROM run").fetchone()[0])

    def decide(proposal, decision):
        repair.decide(db, story.source(), proposal["id"], proposal["digest"], decision, REVIEWER)

    proposal = draft("renamed")
    decide(proposal, "approve")
    waiting = _answer(report(story.path, story.source(), DAY))
    run_import(db, story.source(), "S2")
    result = {"old": proposal["old"], "new": proposal["new"], "notice": list(proposal["documents"].values()), "reviewer": REVIEWER,
              "approved": waiting, "read again": _answer(report(story.path, story.source(), DAY))}
    decide(draft("renamed"), "reject")
    result["rejected"] = _answer(report(story.path, story.source(), DAY))
    proposal = draft("renamed")
    db.execute("UPDATE carrier_file SET notice = 0")
    result["withdrawn"] = _refusal(lambda: decide(proposal, "approve"))
    result["no notice"] = _refusal(lambda: draft("silent"))
    return result


def record():
    presets = {p["id"]: p for p in scenarios.presets()}
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "site.db"
        with closing(connect(path)) as db:
            story = Story(db, path)
            cases = [_case(story, name, LABELS[name], preset) for name, preset in presets.items()]
            cases.append(_case(BothMissing(db, path), "both", LABELS["both"], presets["lost"]))
            fixed = _repair(db, story, presets)
        big = many(Path(folder))
    results = [{"plain": r["plain"], **{k: r["checked"][k] for k in ("status", "display", "low", "high", "message") if k in r["checked"]}} for r in big["results"]]
    return {"plain sql": QUERY, "cases": cases, "repair": fixed, "many": {"truth": big["truth"], "results": results}}


def saved(page):
    return json.loads(BLOCK.search(page)[2])


if __name__ == "__main__":
    lines = json.dumps(record(), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    PAGE.write_text(BLOCK.sub(lambda m: m[1] + lines + m[3], PAGE.read_text("utf-8")), "utf-8", newline="\n")
    print(f"Saved {len(lines):,} characters into {PAGE.name}")

"""On-time delivery for one day from one published export, with everything needed to check it."""
import json
import math
from datetime import date, timedelta

from .store import connect

ROWS_SHOWN = 1_000  # the counts always cover every shipment
NAMES_SHOWN = 5
LEFT_OUT_PERCENT = 5  # above this share of the carrier's list, the reader is told how many parcels the carrier took out
ON_TIME = "delivered_at <= promised_at"
THAT_DAY = "promised_at >= :start_utc AND promised_at < :end_utc"
SQL = f"""SELECT hub, count(*) AS denominator, sum({ON_TIME}) AS numerator
FROM shipment
WHERE run_id = :run AND {THAT_DAY}
GROUP BY hub ORDER BY hub"""
ROWS = f"SELECT shipment_id, hub, promised_at, delivered_at, ref, {ON_TIME} AS on_time FROM shipment WHERE run_id = :run AND {THAT_DAY}"


def _no(status, code, message):
    return {"status": status, "code": code, "message": message}


def _rule_for(day, cards):
    """The one approved delivery rule in force that day, or a refusal."""
    rules = [c for c in cards if c["metric"] == "delivery" and (c["from"] or "") <= day and (c["until"] is None or day < c["until"])]
    if not rules:
        return _no("abstain", "NO_RULE", f"There is no approved delivery rule for {day}.")
    if len(rules) > 1:
        return _no("abstain", "CONFLICTING_RULES", f"Rules {' and '.join(c['id'] for c in rules)} both claim {day}. Someone has to settle that first.")
    if not rules[0]["executable"]:
        return _no("abstain", "NOT_COMPUTABLE", f"{day} falls under an older rule, {rules[0]['id']}, which this program cannot calculate. {rules[0]['text']}")
    return rules[0]


def report(path, source, day, revision=None):
    """Read the newest export attempted. Name a revision to read an older one."""
    try:
        day = date.fromisoformat(day)
        end = day + timedelta(days=1)
    except (TypeError, ValueError, OverflowError):
        return _no("abstain", "BAD_DAY", "Choose a real day.")
    rule = _rule_for(day.isoformat(), source.cards)
    if "status" in rule:
        return rule
    db = connect(path, read_only=True)
    try:
        db.execute("BEGIN")  # one consistent view, whatever is imported meanwhile
        newest = db.execute("SELECT revision, exported_at FROM run ORDER BY exported_at DESC, id DESC LIMIT 1").fetchone()
        wanted = revision or (newest and newest["revision"])
        attempts = db.execute("SELECT * FROM run WHERE revision = ? ORDER BY id DESC", (wanted,)).fetchall()
        if not attempts:
            return _no("unavailable", "NOT_IMPORTED", "That export has not been imported yet.")
        problem = json.loads(attempts[0]["reason"]) if attempts[0]["reason"] else None
        run = next((r for r in attempts if r["state"] == "published"), None)
        if run is None:
            return _no("unavailable", problem["code"], f"No figure for {wanted}, because the export was blocked. {problem['message']}")

        parameters = {"run": run["id"], "start_utc": f"{day}T00:00:00Z", "end_utc": f"{end}T00:00:00Z"}
        groups = {r["hub"]: {"numerator": r["numerator"], "denominator": r["denominator"]} for r in db.execute(SQL, parameters)}
        rows = [dict(r) for r in db.execute(f"SELECT s.*, (SELECT original_json FROM raw_row r WHERE r.run_id = :run AND r.shipment_id"
                                            f" = s.shipment_id AND r.ref = s.ref) AS original_json FROM ({ROWS} LIMIT {ROWS_SHOWN}) s", parameters)]
        for hub, group in groups.items():
            group["ids"] = [r["shipment_id"] for r in rows if r["hub"] == hub]
        doubt = [dict(r) for r in db.execute(
            "SELECT shipment_id, why, count(*) OVER () AS total FROM unresolved WHERE run_id = :run"
            f" AND (promised_at IS NULL OR {THAT_DAY}) LIMIT {ROWS_SHOWN}", parameters)]
        reviewer = db.execute("SELECT reviewer FROM proposal WHERE run_id = ? AND status = 'approved'", (run["parent_id"],)).fetchone()
        return {
            **_result(groups, doubt), "revision": run["revision"], "exported_at": run["exported_at"], "day": str(day),
            "older_export": run["exported_at"] < newest["exported_at"],
            "warning": " ".join([*([f"A later copy of {wanted} was blocked. {problem['message']}"] if problem else []), *_new_in(db, run["id"]), *_left_out(db, run["id"])]) or None,
            "groups": groups, "rows": rows, "raw_refs": [r["ref"] for r in rows], "eligible": [r["shipment_id"] for r in rows],
            "on_time": [r["shipment_id"] for r in rows if r["on_time"]], "change": _change(db, run, parameters),
            "excluded": [dict(r) for r in db.execute("SELECT shipment_id, ref, issue, original_json FROM raw_row"
                                                     " WHERE run_id = ? AND disposition = 'quarantined' LIMIT 1000", (run["id"],))],
            "rule": rule["id"], "rule_text": rule["text"], "sql": SQL, "parameters": parameters, "run_id": run["id"],
            "parent_id": run["parent_id"], "delivered_field": run["delivered_field"], "reviewer": reviewer["reviewer"] if reviewer else None}
    finally:
        db.close()


def _new_in(db, run_id):
    """One sentence for new fields and one for new hubs, if the file has any. They do not stop it, but the reader must know."""
    for kind, use in (("field", "not used"), ("hub", "counted like the others")):
        rows = db.execute("SELECT name, count(*) OVER () AS total FROM novelty WHERE run_id = ? AND kind = ? ORDER BY name LIMIT ?",
                          (run_id, kind, NAMES_SHOWN)).fetchall()
        if rows:
            more = rows[0]["total"] - len(rows)
            yield (f"New {kind}{'s' if len(rows) > 1 else ''} in this file, {use}: {', '.join(repr(r['name'][:40]) for r in rows)}"
                   + (f" and {more} more." if more else "."))


def _left_out(db, run_id):
    """Parcels the carrier itself calls unusable are not counted. That is agreed, but it could also hide late ones."""
    listed, unusable = db.execute("SELECT count(*), sum(unusable) FROM listed WHERE run_id = ?", (run_id,)).fetchone()
    if unusable and unusable > NAMES_SHOWN and 100 * unusable > LEFT_OUT_PERCENT * listed:  # the page names a handful anyway
        yield f"The carrier called {unusable} of its {listed} listed parcels unusable. They are left out, which can hide late ones."


def _result(groups, doubt):
    """An exact number, or the lowest and highest it can be when a few shipments are in doubt.

    Each shipment in doubt may turn out on time, late, or not promised that day, so the true rate lies between the two.
    """
    on_time, promised = (sum(g[key] for g in groups.values()) for key in ("numerator", "denominator"))
    if not doubt:
        return {"status": "answer", **_rate(on_time, promised)}
    total = doubt[0].pop("total")
    low, high = on_time / (promised + total), (on_time + total) / (promised + total)
    return {"status": "range", "low": low, "high": high, "sure_on_time": on_time, "sure_promised": promised, "doubtful": total,
            "doubt": [{"shipment_id": d["shipment_id"], "why": d["why"]} for d in doubt],
            "display": f"{math.floor(1000 * low) / 10:.1f}% to {math.ceil(1000 * high) / 10:.1f}%"}


def _rate(on_time, promised):
    return {"numerator": on_time, "denominator": promised,
            "display": f"{100 * on_time / promised:.1f}%" if promised else "No eligible deliveries"}


def _change(db, run, parameters):
    """What moved since the export before this one. It says which shipments, never why."""
    previous = db.execute("SELECT id, revision FROM run WHERE state = 'published' AND exported_at < ? ORDER BY exported_at DESC LIMIT 1",
                          (run["exported_at"],)).fetchone()
    if previous is None:
        return None
    before = {**parameters, "before": previous["id"]}
    moved = db.execute(f"""SELECT coalesce(new.shipment_id, old.shipment_id) AS id, old.on_time AS was, new.on_time AS now
        FROM ({ROWS}) new FULL JOIN ({ROWS.replace(':run', ':before')}) old ON new.shipment_id = old.shipment_id
        WHERE new.on_time IS NOT old.on_time ORDER BY 1 LIMIT {ROWS_SHOWN}""", before).fetchall()
    counts = db.execute(SQL, {**parameters, "run": previous["id"]}).fetchall()
    return {"from": previous["revision"], **_rate(sum(c["numerator"] for c in counts), sum(c["denominator"] for c in counts)),
            "added": [r["id"] for r in moved if r["was"] is None], "removed": [r["id"] for r in moved if r["now"] is None],
            "restated": [r["id"] for r in moved if r["was"] is not None and r["now"] is not None]}

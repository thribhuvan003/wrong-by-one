"""The ordinary report to compare with: read the file, load a table, run a saved query. Shares no code with the checked one."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime

QUERY = """SELECT id, delivered <= due FROM shipment
WHERE due >= :day || 'T00:00:00Z' AND due < date(:day, '+1 day') || 'T00:00:00Z' ORDER BY id"""


def plain_report(source, revision, delivered_field, day):
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE shipment (id TEXT PRIMARY KEY, hub TEXT, due TEXT, delivered TEXT)")
        cursor = None
        while True:
            page = json.loads(source.page(revision, cursor))
            for item in page["items"]:
                try:
                    datetime.strptime(item[delivered_field], "%Y-%m-%dT%H:%M:%SZ")
                except (ValueError, TypeError):
                    continue  # an ordinary script skips what it cannot read
                db.execute("INSERT OR REPLACE INTO shipment VALUES (?,?,?,?)", (item["id"], item["hub"], item["due"], item[delivered_field]))
            cursor = page["next"]
            if cursor is None:
                break
        rows = db.execute(QUERY, {"day": day}).fetchall()
    eligible, on_time = [i for i, _ in rows], [i for i, early in rows if early]
    return {"numerator": len(on_time), "denominator": len(rows), "eligible": eligible, "on_time": on_time,
            "display": f"{100 * len(on_time) / len(rows):.1f}%" if rows else "No deliveries"}

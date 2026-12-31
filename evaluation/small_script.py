"""The smallest rival worth trying: load the rows, compare IDs with the list in SQL, and give the count, a range or nothing.

It uses the same 1% limit as the program. Whatever the program does beyond this file has to earn its place against it.
Written by the author of the program, who had seen the first two sets of damage but not the third.
"""
import json
import sqlite3
from contextlib import closing
from datetime import datetime

from feedcheck.plain import QUERY

UNEXPECTED = "SELECT id FROM shipment EXCEPT SELECT id FROM expected"
MISSING = "SELECT count(*) FROM (SELECT id FROM expected EXCEPT SELECT id FROM shipment)"


def small_report(source, revision, day, limit=0.01):
    index = source.index(revision)
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE shipment (id TEXT PRIMARY KEY, due TEXT, delivered TEXT)")
        db.execute("CREATE TABLE expected (id TEXT PRIMARY KEY) WITHOUT ROWID")
        db.executemany("INSERT OR IGNORE INTO expected VALUES (?)", ((i,) for i in index["advertised_ids"]))
        listed = db.execute("SELECT count(*) FROM expected").fetchone()[0]
        db.executemany("DELETE FROM expected WHERE id = ?", ((i,) for i in index["permitted_reject_ids"]))
        cursor = None
        while True:
            page = json.loads(source.page(revision, cursor))
            for item in page["items"]:
                try:
                    datetime.strptime(item["actual"], "%Y-%m-%dT%H:%M:%SZ")
                except ValueError:
                    continue  # it will show up as missing
                db.execute("INSERT OR REPLACE INTO shipment VALUES (?,?,?)", (item["id"], item["due"], item["actual"]))
            cursor = page["next"]
            if cursor is None:
                break
        missing = db.execute(MISSING).fetchone()[0]
        doubt = missing + db.execute(f"DELETE FROM shipment WHERE id IN ({UNEXPECTED})").rowcount
        if doubt > limit * listed:
            return None
        rows = db.execute(QUERY, {"day": day}).fetchall()
    on_time, total = sum(early for _, early in rows), len(rows)
    return (on_time / (total + doubt), (on_time + doubt) / (total + doubt), "range") if doubt else (on_time, total)

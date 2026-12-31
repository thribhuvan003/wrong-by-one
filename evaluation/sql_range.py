"""The strict SQL checks, allowed to give a range too. Same tests, same staging, same 1% limit as the program.

`sql_checks.py` was written from contract.md, which asks for two whole numbers, so it had to refuse where the program could give a
range. A reviewer said that this made the comparison unfair. This file answers the reviewer. The author of the program wrote it.
"""
import sqlite3

from evaluation.sql_checks import SCHEMA, STAGING, TESTS, ChecksFailed, load

ROW_TESTS = {"advertised_shipment_present", "shipment_advertised", "due_readable", "actual_readable", "one_answer_per_shipment",
             "not_delivered_after_export", "plausible_gap", "admitted_row_is_unusable"}  # these name parcels; the others condemn the file


def sql_range_report(source, revision, day, path, limit=0.01):
    db = sqlite3.connect(path)
    try:
        db.executescript(SCHEMA)
        load(db, source, revision, day)
        db.executescript(STAGING + "CREATE TABLE doubt (id PRIMARY KEY) WITHOUT ROWID;")
        for name, severity, query in TESTS:
            if name in ROW_TESTS:
                db.execute(f"INSERT OR IGNORE INTO doubt SELECT id FROM ({query})")
            elif severity == "error" and db.execute(f"SELECT 1 FROM ({query})").fetchone():
                raise ChecksFailed(name)
        doubt, listed = (db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in ("doubt", "advertised"))
        if doubt > limit * listed:
            raise ChecksFailed(f"{doubt} parcels in doubt")
        on_time, total = db.execute("SELECT coalesce(sum(good), 0), count(*) FROM (SELECT max(outcome = 'on time') AS good FROM today"
                                    " WHERE id NOT IN (SELECT id FROM doubt) GROUP BY id)").fetchone()
        return (on_time / (total + doubt), (on_time + doubt) / (total + doubt), "range") if doubt else (on_time, total)
    finally:
        db.close()

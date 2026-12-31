"""On-time report guarded by SQL tests, dbt style: raw tables, staging, tests that return failing rows, then the metric."""
import json
import logging
import sqlite3

log = logging.getLogger(__name__)


class ChecksFailed(Exception):
    """At least one test of error severity returned rows."""


SCHEMA = """
PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF; PRAGMA cache_size = -65536;
CREATE TABLE run (day, revision, index_revision, exported_at);
CREATE TABLE raw_pages (page_no INTEGER PRIMARY KEY, revision);
CREATE TABLE raw_shipments (id, hub, due, actual);
CREATE TABLE advertised (id PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE admitted (id PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE stg_shipments (id, due, actual, hub, due_day, due_at, actual_at, is_admitted, outcome,
    PRIMARY KEY (id, due, actual, hub)) WITHOUT ROWID;
"""

# The key drops word-for-word repeats. due_at and actual_at are NULL unless written exactly as agreed; due_day survives a typo
# in the time of day, so a bad row that clearly belongs to another day does not stop this day's report.
STAGING = """
INSERT OR IGNORE INTO stg_shipments
WITH trimmed AS (
    SELECT coalesce(trim(id), '') AS id, coalesce(trim(due), '') AS due, coalesce(trim(actual), '') AS actual,
           coalesce(trim(hub), '') AS hub
    FROM raw_shipments),
typed AS (
    SELECT *,
        CASE WHEN length(due) = 20 AND due LIKE '%Z' AND date(substr(due, 1, 10)) = substr(due, 1, 10)
             THEN substr(due, 1, 10) END AS due_day,
        CASE WHEN strftime('%Y-%m-%dT%H:%M:%SZ', due) = due THEN due END AS due_at,
        CASE WHEN strftime('%Y-%m-%dT%H:%M:%SZ', actual) = actual THEN actual END AS actual_at,
        id IN (SELECT id FROM admitted) AS is_admitted
    FROM trimmed)
SELECT *, CASE WHEN due_day IS NULL THEN 'unknown'
               WHEN due_day <> (SELECT day FROM run) THEN 'other day'
               WHEN due_at IS NULL OR actual_at IS NULL THEN 'unknown'
               WHEN actual_at <= due_at THEN 'on time' ELSE 'late' END
FROM typed;
CREATE VIEW usable AS SELECT * FROM stg_shipments WHERE NOT is_admitted;
CREATE VIEW today AS SELECT * FROM usable WHERE due_day = (SELECT day FROM run);
"""

TESTS = [  # (name, severity, query returning failing rows)
    # error: pages or lists from another export describe other shipments, so nothing below could be trusted.
    ("one_revision", "error", """SELECT page_no FROM raw_pages, run WHERE raw_pages.revision IS NOT run.revision
        UNION ALL SELECT 'index' FROM run WHERE index_revision IS NOT revision"""),
    # error: the "no later than the export" test silently passes everything if this is not a time.
    ("export_time_readable", "error", """SELECT exported_at FROM run
        WHERE exported_at IS NULL OR strftime('%Y-%m-%dT%H:%M:%SZ', exported_at) IS NOT exported_at"""),
    # error, no tolerance: a missing row hides its due day, so any one of them may belong in the answer.
    ("advertised_shipment_present", "error", """SELECT id FROM advertised a
        WHERE NOT EXISTS (SELECT 1 FROM stg_shipments s WHERE s.id = a.id) AND id NOT IN (SELECT id FROM admitted)"""),
    # error: a row the carrier never listed would be counted; on other days it cannot be, so it only warns below.
    ("shipment_advertised", "error", "SELECT id FROM today t WHERE NOT EXISTS (SELECT 1 FROM advertised a WHERE a.id = t.id)"),
    # error: a due we cannot place on a day, or cannot compare with on this day, may change either number.
    ("due_readable", "error", """SELECT id, due FROM usable
        WHERE due_day IS NULL OR (due_at IS NULL AND due_day = (SELECT day FROM run))"""),
    # error, no tolerance: the carrier admits its unusable rows, so an unadmitted one is news and moves the answer.
    ("actual_readable", "error", "SELECT id, actual FROM today WHERE actual_at IS NULL"),
    # error: two versions of a shipment that give different answers; versions that agree on the answer only warn.
    ("one_answer_per_shipment", "error", "SELECT id FROM usable GROUP BY id HAVING min(outcome) <> max(outcome)"),
    # error: the contract rules it out, so the time is wrong and "late" cannot be believed.
    ("not_delivered_after_export", "error", "SELECT id, actual FROM today, run WHERE actual_at > run.exported_at"),
    # error: more than 7 days early or 30 late is a mistyped date, not a delivery. Also looks at rows delivered around this
    # day but promised elsewhere, since a mistyped due drops a shipment out of the day. Milder gaps do happen.
    ("plausible_gap", "error", """SELECT id, due, actual FROM usable, run
        WHERE julianday(actual_at) - julianday(due_at) NOT BETWEEN -7 AND 30
          AND (due_day = day OR abs(julianday(actual_at) - julianday(day)) <= 2)"""),
    # error: an admitted row with a good time contradicts the admission, so leaving it out may be wrong.
    ("admitted_row_is_unusable", "error", """SELECT id, actual FROM stg_shipments, run
        WHERE is_admitted AND due_day = day AND actual_at IS NOT NULL"""),
    # error past 20 rows and 20%: times cut down to dates all read as midnight, hence on time; a few midnights are normal.
    ("times_not_truncated", "error", """SELECT count(*) AS midnights FROM today
        HAVING sum(actual_at LIKE '%T00:00:00Z') > max(20, 0.2 * count(*))"""),
    # error: an empty day means the wrong file or day far more often than a true "0 of 0".
    ("day_has_shipments", "error", "SELECT day FROM run WHERE NOT EXISTS (SELECT 1 FROM today)"),
    # warn: faults confined to other days or to left-out rows cannot reach this answer, but the carrier should hear of them.
    ("other_rows_clean", "warn", """SELECT id FROM stg_shipments, run WHERE (is_admitted OR due_day <> day)
        AND (due_at IS NULL OR (actual_at IS NULL AND NOT is_admitted) OR actual_at > exported_at
             OR id NOT IN (SELECT id FROM advertised))"""),
    # warn: same answer from every version, yet the repeats were promised to be word for word.
    ("repeats_identical", "warn", "SELECT id FROM stg_shipments GROUP BY id HAVING count(*) > 1"),
    # warn: hub plays no part in this answer.
    ("hub_accepted_values", "warn", "SELECT id, hub FROM stg_shipments WHERE hub NOT IN ('North', 'South')"),
    # warn: the answer follows the contract, but over 5% left out deserves a caveat.
    ("admitted_share", "warn", """SELECT count(*) FROM admitted
        HAVING count(*) > 0.05 * (SELECT count(*) FROM advertised)"""),
    # warn: an export taken before the day ended may lack late deliveries, but the contract does not forbid it.
    ("day_was_over", "warn", "SELECT exported_at FROM run WHERE exported_at < date(day, '+1 day')"),
]

METRIC = "SELECT coalesce(sum(on_time), 0), count(*) FROM (SELECT max(outcome = 'on time') AS on_time FROM today GROUP BY id)"


def load(db, source, revision, day):
    index = source.index(revision)
    db.execute("INSERT INTO run VALUES (?, ?, ?, ?)", (str(day), revision, index["revision"], index["exported_at"]))
    db.executemany("INSERT OR IGNORE INTO advertised VALUES (trim(?))", ((i,) for i in index["advertised_ids"]))
    db.executemany("INSERT OR IGNORE INTO admitted VALUES (trim(?))", ((i,) for i in index["permitted_reject_ids"]))
    cursor, seen = None, set()
    while cursor not in seen:
        seen.add(cursor)
        page = json.loads(source.page(revision, cursor))
        db.execute("INSERT INTO raw_pages (revision) VALUES (?)", (page["revision"],))
        db.executemany("INSERT INTO raw_shipments VALUES (?, ?, ?, ?)",
                       ((r.get("id"), r.get("hub"), r.get("due"), r.get("actual")) for r in page["items"]))
        cursor = page["next"]
        if cursor is None:
            return
    raise ChecksFailed(f"page cursor {cursor!r} repeats, so the export never ends")


def sql_checked_report(source, revision, day, path):
    db = sqlite3.connect(path)
    try:
        db.executescript(SCHEMA)
        load(db, source, revision, day)
        db.commit()
        db.executescript(STAGING)
        errors = []
        for name, severity, query in TESTS:
            failures = db.execute(f"SELECT count(*) FROM ({query})").fetchone()[0]
            if failures and severity == "error":
                errors.append(f"{name}: {failures}")
            elif failures:
                log.warning("%s: %d failing rows", name, failures)
        if errors:
            raise ChecksFailed("; ".join(errors))
        return db.execute(METRIC).fetchone()
    finally:
        db.close()

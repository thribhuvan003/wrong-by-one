"""Read one full export, keep the originals, and publish it only if it can be trusted.

Rows are written page by page and compared inside SQLite, so the whole file is never in memory at once.
"""
import hashlib
import json
import re
from functools import lru_cache
from datetime import datetime, timedelta, timezone

from .source import PageUnavailable
from .store import get_run, now, to_json, transaction

HUBS = ("North", "South")  # any other name is used too, with a warning
PAGE_FIELDS = {"revision", "items", "next"}
DELIVERED_FIELDS = ("actual", "delivered_at")  # the original name and the only permitted repair
MAX_PAGES, MAX_ROWS = 10_000, 2_000_000
UNRESOLVED_PERCENT = 1  # up to this share of the carrier's list may be in doubt; the report then gives a range, not a number
FAR_OFF = timedelta(days=30)
# What the rate uses. Copies of a row may differ in anything else, even in the delivery time if both are on time or both are late.
# SQLite cannot read JSON nested very deeply: such copies stay in doubt.
CORE = ("CASE WHEN json_valid({0}.original_json, 2) THEN json_extract({0}.original_json, '$.id', '$.hub') || unixepoch(json_extract({0}.original_json, '$.due'))"
        " || (unixepoch(json_extract({0}.original_json, :delivered)) <= unixepoch(json_extract({0}.original_json, '$.due'))) END")
MOMENT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.0+)?(Z|[+-][0-9]{2}:[0-9]{2})")  # the zone must be written out


class RowError(ValueError):
    """One bad row. It is set aside and never counted."""


class Blocked(Exception):
    """The export cannot be trusted. Nothing from it is published."""
    def __init__(self, code, message, **detail):
        super().__init__(message)
        self.reason = {"code": code, "message": message, **detail}


class AlreadyPublished(Exception):
    """The same export with the same content was published before."""


class Repeated(dict):
    """A JSON object that names a field twice. Python would keep the last value without a word, so `pairs` keeps them all."""
    def __init__(self, pairs):
        super().__init__(pairs)
        self.pairs = pairs


def _object(pairs):
    row = dict(pairs)
    return row if len(row) == len(pairs) else Repeated(pairs)


def parse_utc(text):
    """The moment in UTC, always written the same way, so that text can be compared in SQL. A time without a zone is refused, not guessed."""
    if not isinstance(text, str):
        raise RowError(f"not a whole second with a time zone: {text!r}")
    return _parse_utc_text(text)


@lru_cache(maxsize=8192)
def _parse_utc_text(text):
    # Bounded cache: telemetry/export timestamps often repeat. Invalid values are not cached.
    if not MOMENT.fullmatch(text):
        raise RowError(f"not a whole second with a time zone: {text!r}")
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError) as error:
        raise RowError(f"not a real date and time: {text!r}") from error


def run_import(db, source, revision):
    """Import one export in a single transaction, so a crash leaves no half-finished run behind."""
    index = source.index(revision)
    exported_at = parse_utc(index["exported_at"])
    try:
        with transaction(db):
            repair = _approved_repair(db, exported_at, source.docs(revision))
            field, parent = (repair["new"], repair["run_id"]) if repair else (DELIVERED_FIELDS[0], None)
            run_id = db.execute(
                "INSERT INTO run (revision, exported_at, delivered_field, parent_id, at, state) VALUES (?,?,?,?,?,'reading')",
                (revision, exported_at, field, parent, now())).lastrowid
            try:
                content = _keep_list(db, run_id, index)
                drift = _read(db, source, revision, run_id, field, exported_at, content)
                _compare(db, run_id, field)
                _check_doubt(db, run_id, drift)
                _check_same_as_reviewed(db, revision, run_id, parent)
                _check_not_published(db, revision, content.hexdigest())
                db.execute("UPDATE run SET state = 'published', content = ? WHERE id = ?", (content.hexdigest(), run_id))
            except Blocked as stop:
                db.execute("DELETE FROM shipment WHERE run_id = ?", (run_id,))
                db.execute("UPDATE run SET state = 'blocked', reason = ? WHERE id = ?", (to_json(stop.reason), run_id))
    except AlreadyPublished as earlier:  # the second reading has been rolled back
        run_id = earlier.args[0]
    return get_run(db, run_id)


def _approved_repair(db, exported_at, docs):
    """The latest approval that still applies: every document it relied on must be active and word for word the same."""
    for repair in db.execute(
            "SELECT p.new, p.run_id, p.documents FROM proposal p JOIN run r ON r.id = p.run_id"
            " WHERE p.status = 'approved' AND r.exported_at <= ? ORDER BY r.exported_at DESC, p.id DESC", (exported_at,)):
        if all(docs.get(ref) == text for ref, text in json.loads(repair["documents"]).items()):
            return repair
    return None


def _keep_list(db, run_id, index):
    """Store the carrier's own list. Returns a running hash of everything the export contains."""
    content = hashlib.sha256(index["exported_at"].encode())

    def ids(name):
        for shipment_id in index[name]:
            content.update(f"\n{shipment_id}".encode())
            yield run_id, shipment_id
    db.executemany("INSERT OR IGNORE INTO listed (run_id, shipment_id) VALUES (?,?)", ids("advertised_ids"))
    content.update(b"\n\n")
    db.executemany("INSERT INTO listed VALUES (?,?,1) ON CONFLICT DO UPDATE SET unusable = 1", ids("permitted_reject_ids"))
    return content


def _read(db, source, revision, run_id, field, exported_at, content):
    """Store every page and row. Returns details of the first row whose fields were wrong, if any."""
    docs = " ".join(source.docs(revision).values())
    if "GET /shipments" not in docs or "cursor" not in docs:
        raise Blocked("UNSUPPORTED_SOURCE", "The documents do not describe GET /shipments with a cursor, the only kind of feed supported.")
    cursor, used, total, drift = None, set(), 0, None
    for page in range(1, MAX_PAGES + 1):
        body = _read_page(db, source, revision, run_id, page, cursor, content)
        _keep_new(db, run_id, "field", {name: f"{revision}/p{page}" for name in body.keys() - PAGE_FIELDS})
        checked = [(f"{revision}/p{page}/{n}", to_json(getattr(item, "pairs", item)), *_check_row(item, field, exported_at)) for n, item in enumerate(body["items"])]
        changed = [n for n, row in enumerate(checked) if row[6] == "SCHEMA_DRIFT"]
        whole_page = page == 1 and changed and len(changed) == len(checked)
        db.executemany("INSERT INTO raw_row VALUES (?,?,?,?,?,?,NULL)", [
            (run_id, ref, original, "unchecked" if whole_page else "quarantined" if code else "accepted", shipment_id, why)
            for ref, original, shipment_id, _, _, _, code, why in checked])
        if changed and not drift:
            drift = _drift(checked[changed[0]][0], body["items"][changed[0]], field)
        if whole_page:  # not a bad row but a new format
            raise Blocked("SCHEMA_DRIFT", **drift)
        if body["revision"] != revision:
            raise Blocked("REVISION_MIXED", f"Page {page} belongs to export {body['revision']}, not {revision}.", page=page)
        total += len(checked)
        if total > MAX_ROWS:
            raise Blocked("TOO_LARGE", f"The export has more than {MAX_ROWS} rows.")
        db.executemany("INSERT OR IGNORE INTO shipment VALUES (?,?,?,?,?,?)", [
            (run_id, shipment_id, hub, due, delivered, ref) for ref, _, shipment_id, hub, due, delivered, code, _ in checked if not code])
        usable = [(row[0], item) for row, item in zip(checked, body["items"]) if not row[6]]
        _keep_new(db, run_id, "field", {name: ref for ref, item in reversed(usable) if len(item) > 4 for name in item.keys() - {"id", "hub", "due", field}})
        _keep_new(db, run_id, "hub", {item["hub"]: ref for ref, item in reversed(usable) if item["hub"] not in HUBS})
        db.executemany("INSERT OR IGNORE INTO unresolved VALUES (?,?,?,?,?)", [
            (run_id, shipment_id or ref, code, why, due) for ref, _, shipment_id, _, due, _, code, why in checked if code])
        cursor = body["next"]
        if cursor is None:
            return drift
        if cursor in used:
            raise Blocked("REPEATED_CURSOR", f"Page {page} points back to a page already read.", page=page)
        used.add(cursor)
    raise Blocked("TOO_LARGE", f"The export did not finish within {MAX_PAGES} pages.")


def _keep_new(db, run_id, kind, names):
    """Remember a field or hub nobody has explained, and where it first appeared. It blocks nothing, but the report names it."""
    db.executemany("INSERT OR IGNORE INTO novelty VALUES (?,?,?,?)", [(run_id, kind, name, ref) for name, ref in names.items()])


def _read_page(db, source, revision, run_id, page, cursor, content):
    """Store the page before judging it, so the evidence survives a block."""
    try:
        text = source.page(revision, cursor)
    except PageUnavailable as error:
        raise Blocked("PAGE_UNAVAILABLE", f"Page {page} could not be read.", page=page) from error
    db.execute("INSERT INTO raw_page VALUES (?,?,?)", (run_id, page, text))
    content.update(f"\n\n{text}".encode())
    try:
        body = json.loads(text, object_pairs_hook=_object)
        to_json(body).encode("utf-8")  # broken characters cannot be stored
    except (ValueError, RecursionError) as error:
        raise Blocked("BAD_PAGE", f"Page {page} is damaged: {error}.", page=page) from error
    if not isinstance(body, dict) or isinstance(body, Repeated) or not body.keys() >= PAGE_FIELDS or not isinstance(body["items"], list) \
            or not isinstance(body["next"], str | None):
        raise Blocked("BAD_PAGE", f"Page {page} does not have one revision, items and next.", page=page)
    return body


def _check_row(item, field, exported_at):
    """Shipment ID, hub, promised, delivered, then a problem code and explanation, or two Nones."""
    shipment_id = item.get("id") if isinstance(item, dict) else None
    shipment_id, due = shipment_id if isinstance(shipment_id, str) and shipment_id else None, None
    if isinstance(item, Repeated):
        if [name for name, _ in item.pairs].count("id") == 1 and shipment_id:
            return shipment_id, None, None, None, "UNUSABLE", "a field is sent twice"
        return None, None, None, None, "UNIDENTIFIABLE_ROW", "no single shipment ID"
    if not isinstance(item, dict) or not item.keys() >= {"id", "hub", "due", field} or item.keys() >= set(DELIVERED_FIELDS):
        return shipment_id, None, None, None, "SCHEMA_DRIFT", _drift(None, item, field)["message"]
    if shipment_id is None:
        return None, None, None, None, "UNIDENTIFIABLE_ROW", "no usable shipment ID"
    if shipment_id != shipment_id.strip():  # `P1 ` may be a second copy of `P1`
        return shipment_id, None, None, None, "UNUSABLE", "spaces around the shipment ID"
    try:
        due = parse_utc(item["due"])
        if not isinstance(item["hub"], str) or not item["hub"].strip():
            raise RowError(f"not a hub name: {item['hub']!r}")
        delivered = parse_utc(item[field])
        if delivered > exported_at:
            raise RowError(f"delivered after the export was taken: {delivered}")
        if abs(datetime.fromisoformat(delivered) - datetime.fromisoformat(due)) > FAR_OFF:  # often a default such as 1970
            raise RowError(f"delivered more than {FAR_OFF.days} days from the promise: {delivered}")
    except RowError as error:
        return shipment_id, None, due, None, "UNUSABLE", str(error)
    return shipment_id, item["hub"], due, delivered, None, None


def _drift(ref, item, field):
    keys, wanted = set(item) if isinstance(item, dict) else set(), {"id", "hub", "due", field}
    missing, unknown = sorted(wanted - keys), sorted(keys - wanted)
    both = f" The delivery time came as both {' and '.join(DELIVERED_FIELDS)}." if keys >= set(DELIVERED_FIELDS) else ""
    return {"message": "The fields changed." + both + (f" Missing: {', '.join(missing)}." if missing else "")
            + (f" New: {', '.join(unknown)}." if unknown else ""), "ref": ref, "missing_fields": missing, "unknown_fields": unknown}


def _compare(db, run_id, field):
    """Compare rows with each other and with the carrier's list. Whatever disagrees goes to `unresolved` and is not counted."""
    run = {"run": run_id}
    db.execute(f"""UPDATE raw_row SET disposition = 'duplicate', issue = NULL, duplicate_of = first.ref
        FROM (SELECT shipment_id, min(rowid) AS row FROM raw_row WHERE run_id = :run AND shipment_id IS NOT NULL
              GROUP BY shipment_id HAVING count(*) > 1) twice JOIN raw_row first ON first.rowid = twice.row
        WHERE raw_row.run_id = :run AND raw_row.shipment_id = twice.shipment_id AND raw_row.rowid > twice.row
          AND (raw_row.original_json = first.original_json
               OR raw_row.disposition = 'accepted' AND first.disposition = 'accepted' AND {CORE.format('raw_row')} = {CORE.format('first')})""",
               {**run, "delivered": f"$.{field}"})
    db.execute("""INSERT OR REPLACE INTO unresolved
        SELECT :run, shipment_id, 'CONFLICTING_DUPLICATE', 'sent twice with different details', NULL FROM raw_row
        WHERE run_id = :run AND shipment_id IS NOT NULL AND disposition != 'duplicate' GROUP BY shipment_id HAVING count(*) > 1""", run)
    db.execute("""DELETE FROM unresolved WHERE run_id = :run AND code IN ('UNUSABLE', 'SCHEMA_DRIFT')
        AND shipment_id IN (SELECT shipment_id FROM listed WHERE run_id = :run AND unusable)""", run)
    db.execute("""INSERT OR IGNORE INTO unresolved
        SELECT :run, shipment_id, 'MISSING', 'on the carrier''s list but not in the file', NULL FROM listed
        WHERE run_id = :run AND NOT EXISTS (SELECT 1 FROM raw_row r WHERE r.run_id = :run AND r.shipment_id = listed.shipment_id)""", run)
    db.execute("""INSERT OR IGNORE INTO unresolved
        SELECT :run, shipment_id, 'STRANGER', 'not on the carrier''s list', NULL FROM shipment
        WHERE run_id = :run AND NOT EXISTS (SELECT 1 FROM listed l WHERE l.run_id = :run AND l.shipment_id = shipment.shipment_id)""", run)
    db.execute("""INSERT OR IGNORE INTO unresolved
        SELECT :run, shipment_id, 'USABLE', 'the carrier said this row is unusable, but it is not', NULL FROM listed
        WHERE run_id = :run AND unusable AND EXISTS (SELECT 1 FROM shipment s WHERE s.run_id = :run AND s.shipment_id = listed.shipment_id)""", run)
    db.execute("DELETE FROM shipment WHERE run_id = :run AND shipment_id IN (SELECT shipment_id FROM unresolved WHERE run_id = :run)", run)
    db.execute("""UPDATE raw_row SET disposition = 'quarantined', issue = u.why FROM unresolved u
        WHERE u.run_id = :run AND raw_row.run_id = :run AND raw_row.shipment_id = u.shipment_id AND disposition = 'accepted'""", run)


def _check_doubt(db, run_id, drift):
    """Too many shipments in doubt means no report at all. The most basic problem is named first."""
    def ids(sql):  # enough to act on; the tables hold the rest
        return [r[0] for r in db.execute(f"{sql} ORDER BY 1 LIMIT 50", {"run": run_id})]
    counts = dict(db.execute("SELECT code, count(*) FROM unresolved WHERE run_id = ? GROUP BY code", (run_id,)).fetchall())
    listed = db.execute("SELECT count(*) FROM listed WHERE run_id = ?", (run_id,)).fetchone()[0]
    if 100 * sum(counts.values()) <= UNRESOLVED_PERCENT * listed:
        return
    named = {code: ids(f"SELECT shipment_id FROM unresolved WHERE run_id = :run AND code = '{code}'") for code in counts}
    if "CONFLICTING_DUPLICATE" in named:
        first = named["CONFLICTING_DUPLICATE"][0]
        refs = [r[0] for r in db.execute("SELECT ref FROM raw_row WHERE run_id = ? AND shipment_id = ? AND disposition != 'duplicate'"
                                         " ORDER BY rowid LIMIT 2", (run_id, first))]
        raise Blocked("CONFLICTING_DUPLICATE", f"{first} was sent twice with different details, at {refs[0]} and {refs[1]}.",
                      ref=refs[1], shipment_id=first)
    if "SCHEMA_DRIFT" in named:
        raise Blocked("SCHEMA_DRIFT", **drift)
    if "UNIDENTIFIABLE_ROW" in named:
        raise Blocked("UNIDENTIFIABLE_ROW", f"{named['UNIDENTIFIABLE_ROW'][0]} has no usable shipment ID.", ref=named["UNIDENTIFIABLE_ROW"][0])
    missing, unexpected = named.get("MISSING", []), named.get("STRANGER", [])
    if missing or unexpected:
        raise Blocked("INVENTORY_MISMATCH", "The file does not match the carrier's list."
                      + (f" Missing: {_names(missing, counts['MISSING'])}." if missing else "")
                      + (f" Not on the list: {_names(unexpected, counts['STRANGER'])}." if unexpected else ""),
                      missing=missing, unexpected=unexpected)
    rejected = ids("SELECT DISTINCT shipment_id FROM raw_row WHERE run_id = :run AND disposition = 'quarantined' AND issue NOT LIKE 'the carrier said%'")
    permitted = ids("SELECT shipment_id FROM listed WHERE run_id = :run AND unusable")
    raise Blocked("UNEXPECTED_REJECTS", f"Unusable rows: {', '.join(rejected) or 'none'}. Allowed: {', '.join(permitted) or 'none'}.",
                  rejected=rejected, permitted=permitted)


def _names(ids, count):
    return ", ".join(ids) + (f" and {count - len(ids)} more" if count > len(ids) else "")


def _check_same_as_reviewed(db, revision, run_id, parent):
    """An approval covers the pages the reviewer saw, so this export must still contain them unchanged."""
    changed = db.execute(
        "SELECT old.page FROM raw_page old JOIN run ON run.id = old.run_id LEFT JOIN raw_page new ON new.run_id = ? AND new.page = old.page"
        " WHERE old.run_id = ? AND run.revision = ? AND new.body IS NOT old.body", (run_id, parent, revision)).fetchone()
    if changed:
        raise Blocked("CHANGED_SINCE_REVIEW", f"Page {changed['page']} is not the page that was reviewed.", page=changed["page"])


def _check_not_published(db, revision, content):
    """An export must never change once published. Reading the same one again adds nothing."""
    earlier = db.execute("SELECT id, content FROM run WHERE revision = ? AND state = 'published'", (revision,)).fetchone()
    if earlier and earlier["content"] != content:
        raise Blocked("REVISION_CONTENT_CHANGED", f"{revision} was already published with different content.")
    if earlier:
        raise AlreadyPublished(earlier["id"])

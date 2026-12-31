"""Twelve kinds of damage for the shipment feed, written from the contract alone.

FAULTS = {name: (function, visible)}; each function is f(rng, ids, unusable, pages).
The right answer is always the one from the undamaged file.
"""
import json
from collections import Counter
from datetime import datetime, timedelta

DAY = "2026-12-15"
FMT = "%Y-%m-%dT%H:%M:%SZ"


# ---- helpers -------------------------------------------------------------------------------------

def _time(text):
    try:
        return datetime.strptime(text, FMT)
    except (TypeError, ValueError):
        return None


def _text(moment):
    return moment.strftime(FMT)


def _rows(pages):
    """One row per ID, in feed order."""
    seen = {}
    for page in pages:
        for row in page["items"]:
            seen.setdefault(row["id"], row)
    return seen


def _good(pages, unusable):
    """Usable rows promised on the reported day."""
    bad = set(unusable)
    return [r for r in _rows(pages).values()
            if r["id"] not in bad and _time(r["due"]) and _time(r["actual"]) and r["due"].startswith(DAY)]


def _late(rows):
    return [r for r in rows if _time(r["actual"]) > _time(r["due"])]


def _some(rng, rows, low, high):
    return rng.sample(rows, min(len(rows), rng.randint(low, high)))


def _replace(pages, changed):
    """Put new rows in place of every copy of the given IDs, so repeated rows stay word for word the same."""
    for page in pages:
        page["items"] = [dict(changed[r["id"]]) if r["id"] in changed else r for r in page["items"]]


def _other_side(rng, row):
    """A believable time that turns on time into late, or late into on time."""
    due = _time(row["due"])
    minutes = rng.randint(5, 90)
    late = _time(row["actual"]) > due
    return _text(due - timedelta(minutes=minutes) if late else due + timedelta(minutes=minutes))


# ---- damage --------------------------------------------------------------------------------------

def field_written_twice(rng, ids, unusable, pages):
    """Raw JSON where some rows carry "actual" twice: the scanned time, then an old estimate."""
    copies = Counter(r["id"] for p in pages for r in p["items"])
    good = {r["id"] for r in _good(pages, unusable)}
    single = {i for i in good if copies[i] == 1} or good
    at = rng.choice([n for n, p in enumerate(pages) if any(r["id"] in single for r in p["items"])])
    page = pages[at]
    here = [r for r in page["items"] if r["id"] in single]
    old = {r["id"]: _other_side(rng, r) for r in _some(rng, here, 1, 4)}
    parts = []
    for row in page["items"]:
        text = json.dumps(row)
        if row["id"] in old:
            text = text[:-1] + ', "actual": ' + json.dumps(old[row["id"]]) + "}"
        parts.append(text)
    raw = '{"revision": %s, "items": [%s], "next": %s}' % (
        json.dumps(page["revision"]), ", ".join(parts), json.dumps(page["next"]))
    return pages[:at] + [raw] + pages[at + 1:]


def promise_moved_after_a_miss(rng, ids, unusable, pages):
    """Late shipments get a new "due" just after the delivery, on the same day or the next."""
    good = _good(pages, unusable)
    changed = {}
    for row in _some(rng, _late(good) or good, 3, 10):
        new = _time(row["actual"]) + timedelta(minutes=rng.choice([15, 30, 60]))
        changed[row["id"]] = dict(row, due=_text(new.replace(second=0)))
    _replace(pages, changed)


def digits_from_another_alphabet(rng, ids, unusable, pages):
    """Some delivery times use Arabic-Indic digits. The moment they name is unchanged."""
    table = str.maketrans("0123456789", "".join(chr(0x0660 + n) for n in range(10)))
    rows = _some(rng, _good(pages, unusable), 3, 10)
    _replace(pages, {r["id"]: dict(r, actual=r["actual"].translate(table)) for r in rows})


def id_twin_with_a_trailing_space(rng, ids, unusable, pages):
    """One shipment is in the pages and in the ID list twice, the second time as "P000123 "."""
    for row in _some(rng, _good(pages, unusable), 2, 6):
        twin = dict(row, id=row["id"] + " ")
        items = rng.choice(pages)["items"]
        items.insert(rng.randint(0, len(items)), twin)
        ids.insert(ids.index(row["id"]) + 1 if row["id"] in ids else len(ids), twin["id"])


def page_from_another_json_writer(rng, ids, unusable, pages):
    """Same content, legal JSON, other habits: indented, CRLF, fields in another order, escaped punctuation."""
    def quote(value):
        if not isinstance(value, str):
            return json.dumps(value)
        return '"' + "".join(c if c.isascii() and c.isalnum() else "".join(
            "\\u%04x" % int.from_bytes(c.encode("utf-16-be")[k:k + 2], "big")
            for k in range(0, len(c.encode("utf-16-be")), 2)) for c in value) + '"'

    at = rng.randrange(len(pages))
    page = pages[at]
    order = ["actual", "due", "hub", "id"]
    rng.shuffle(order)
    rows = []
    for row in page["items"]:
        names = [n for n in order if n in row] + [n for n in row if n not in order]
        rows.append("    {" + ", ".join('"%s": %s' % (n, quote(row[n])) for n in names) + "}")
    raw = '{\r\n  "next": %s,\r\n  "items": [\r\n%s\r\n  ],\r\n  "revision": %s\r\n}\r\n' % (
        quote(page["next"]), ",\r\n".join(rows), quote(page["revision"]))
    return pages[:at] + [raw] + pages[at + 1:]


def correction_with_only_the_changed_field(rng, ids, unusable, pages):
    """The feed holds an outdated row; a later row for the same ID has the right "actual" and null elsewhere."""
    changed = {}
    for row in _some(rng, _good(pages, unusable), 1, 5):
        changed[row["id"]] = dict(row, actual=_other_side(rng, row))
        pages[-1]["items"].append({"id": row["id"], "hub": None, "due": None, "actual": row["actual"]})
    last = pages[-1]["items"]
    patches = last[len(last) - len(changed):]
    del last[len(last) - len(changed):]
    _replace(pages, changed)
    pages[-1]["items"].extend(patches)


def depot_closed_and_work_moved(rng, ids, unusable, pages):
    """From some hour of the day, everything promised by one hub is listed under the other."""
    rows = _rows(pages)
    good = _good(pages, unusable)
    pivot = rng.choice(good)
    closing, taking = pivot["hub"], "North" if pivot["hub"] == "South" else "South"
    moved = {i: dict(r, hub=taking) for i, r in rows.items()
             if r["hub"] == closing and _time(r["due"]) and r["due"] >= pivot["due"]}
    _replace(pages, moved)


def unusable_list_not_refreshed(rng, ids, unusable, pages):
    """The unusable list still names shipments whose rows have since been repaired and are fine."""
    unusable.extend(r["id"] for r in _some(rng, _good(pages, unusable), 3, 10))
    unusable.sort()


def lost_parcels_archived_everywhere(rng, ids, unusable, pages):
    """Some late shipments are gone from the pages and from the ID list alike."""
    good = _good(pages, unusable)
    gone = {r["id"] for r in _some(rng, _late(good) or good, 3, 10)}
    for page in pages:
        page["items"] = [r for r in page["items"] if r["id"] not in gone]
    ids[:] = [i for i in ids if i not in gone]


def guessed_times_for_broken_rows(rng, ids, unusable, pages):
    """One hub's unusable rows get "actual" = "due" and leave the unusable list."""
    rows = _rows(pages)
    broken = [rows[i] for i in unusable if i in rows and _time(rows[i]["due"])]
    today = [r for r in broken if r["due"].startswith(DAY)]
    if broken:
        hub = rng.choice(today or broken)["hub"]
        fixed = [r for r in broken if r["hub"] == hub]
    else:  # nothing was admitted: the same habit applied to a few scans that looked wrong
        good = _good(pages, unusable)
        fixed = _some(rng, _late(good) or good, 1, 4)
    changed = {r["id"]: dict(r, actual=r["due"]) for r in fixed}
    _replace(pages, changed)
    unusable[:] = [i for i in unusable if i not in changed]


def local_times_with_a_new_offset_field(rng, ids, unusable, pages):
    """One hub writes "actual" in local time, still ending in Z, and adds a field with the offset."""
    hub = rng.choice(_good(pages, unusable))["hub"]
    label, hours = rng.choice([("+01:00", 1), ("+02:00", 2), ("-05:00", -5)])
    changed = {}
    for i, row in _rows(pages).items():
        moment = _time(row["actual"])
        if row["hub"] == hub and moment:
            changed[i] = dict(row, actual=_text(moment + timedelta(hours=hours)), actual_offset=label)
    _replace(pages, changed)


def empty_page_in_the_middle(rng, ids, unusable, pages):
    """A page with no rows but a valid cursor to the next one. Nothing is lost."""
    pages.insert(rng.randint(1, max(1, len(pages) - 1)),
                 {"revision": pages[0]["revision"], "items": [], "next": None})
    for n, page in enumerate(pages):
        page["next"] = "c%d" % (n + 1) if n + 1 < len(pages) else None


FAULTS = {
    "field written twice in a row": (field_written_twice, True),
    "promise moved after a miss": (promise_moved_after_a_miss, False),
    "digits from another alphabet": (digits_from_another_alphabet, True),
    "ID twin with a trailing space": (id_twin_with_a_trailing_space, True),
    "page from another JSON writer": (page_from_another_json_writer, True),
    "correction with only the changed field": (correction_with_only_the_changed_field, True),
    "depot closed and work moved": (depot_closed_and_work_moved, False),
    "unusable list not refreshed": (unusable_list_not_refreshed, True),
    "lost parcels archived everywhere": (lost_parcels_archived_everywhere, False),
    "guessed times for broken rows": (guessed_times_for_broken_rows, False),
    "local times with a new offset field": (local_times_with_a_new_offset_field, True),
    "empty page in the middle": (empty_page_in_the_middle, True),
}

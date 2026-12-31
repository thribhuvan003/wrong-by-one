"""Twelve ways a carrier's export goes wrong or changes. Each is f(rng, ids, unusable, pages)."""
import re
from datetime import datetime, timedelta

FORM = "%Y-%m-%dT%H:%M:%SZ"
EXPORTED = datetime(2026, 12, 17)


def when(text):
    try:
        return datetime.strptime(text, FORM)
    except (TypeError, ValueError):
        return None


def stamp(moment):
    return moment.strftime(FORM)


def by_id(pages):
    """One row per shipment, in ID order, so that rng draws never depend on page order."""
    found = {}
    for page in pages:
        for row in page["items"]:
            found.setdefault(row["id"], row)
    return dict(sorted(found.items()))


def timed(pages):
    return [row for row in by_id(pages).values() if when(row["actual"]) and when(row["due"])]


def pick(rng, rows, low, high):
    """Between low and high (shares of the rows) of them, at least two."""
    count = max(2, round(len(rows) * rng.uniform(low, high)))
    return rng.sample(rows, min(count, len(rows)))


def patch(pages, changes):
    """Apply {id: {field: value}} to every copy of a row, without touching shared dicts."""
    for page in pages:
        page["items"] = [{**row, **changes.get(row["id"], {})} for row in page["items"]]


def flow(pages, rows):
    """Lay rows out again on pages of the usual size."""
    size = max(len(page["items"]) for page in pages)
    blocks = [rows[i:i + size] for i in range(0, len(rows), size)] or [[]]
    last = len(blocks) - 1
    return [{**pages[0], "items": block, "next": None if n == last else f"c{n + 1}"}
            for n, block in enumerate(blocks)]


def all_rows(pages):
    return [row for page in pages for row in page["items"]]


# After a software upgrade one hub's handhelds send local time, and the export still puts a Z on it.
def local_time_as_utc(rng, ids, unusable, pages):
    hub = rng.choice(["North", "South"])
    shift = timedelta(hours=rng.choice([-8, -7, -6, -5, -5, 1, 1, 2]))
    patch(pages, {row["id"]: {"actual": stamp(when(row["actual"]) + shift)}
                  for row in timed(pages) if row["hub"] == hub})


# The carrier's server was overloaded for a moment and its gateway answered one page with an error page.
def gateway_error(rng, ids, unusable, pages):
    code, words = rng.choice([(502, "Bad Gateway"), (503, "Service Temporarily Unavailable"),
                              (504, "Gateway Time-out")])
    text = (f"<html>\r\n<head><title>{code} {words}</title></head>\r\n<body>\r\n"
            f"<center><h1>{code} {words}</h1></center>\r\n<hr><center>nginx</center>\r\n</body>\r\n</html>\r\n")
    broken = rng.randrange(1, len(pages))
    return [text if n == broken else page for n, page in enumerate(pages)]


# The export was refreshed while we were downloading it; rows moved up a few places, so some slipped past us.
def refreshed_midway(rng, ids, unusable, pages):
    start = rng.randrange(1, len(pages) - 1)
    old = pages[start]["revision"]
    number = re.search(r"\d+$", old)
    new = old[:number.start()] + str(int(number.group()) + 1) if number else old + "b"
    rest = all_rows(pages[start:])[rng.randint(2, 9):]
    for page in pages[start:]:
        size = len(page["items"])
        page["items"], rest = rest[:size], rest[size:]
        page["revision"] = new
    while not pages[-1]["items"]:
        pages.pop()
    pages[-1]["next"] = None


# Busy drivers handed parcels over first and tapped "delivered" on the handheld later, back in the van.
def tapped_later(rng, ids, unusable, pages):
    changes = {}
    for row in pick(rng, timed(pages), 0.05, 0.12):
        late = when(row["actual"]) + timedelta(seconds=rng.randint(15 * 60, 150 * 60))
        if late <= EXPORTED:
            changes[row["id"]] = {"actual": stamp(late)}
    patch(pages, changes)


# Customer service rebooked late parcels, and the new promise overwrote the first one.
def promise_overwritten(rng, ids, unusable, pages):
    rows = timed(pages)
    days = {when(row["due"]).date() for row in rows}

    def rebooked(row, extra):
        due, actual = when(row["due"]), when(row["actual"])
        hours = max(0, -((due - actual) // timedelta(hours=1)))
        return due + timedelta(hours=hours + extra)

    late = [row for row in rows if when(row["actual"]) > when(row["due"])
            and rebooked(row, 2).date() in days]
    pool = late or [row for row in rows if rebooked(row, 2).date() in days] or rows
    patch(pages, {row["id"]: {"due": stamp(rebooked(row, rng.randint(1, 2)))}
                  for row in pick(rng, pool, 0.15, 0.5)})


# The list of unusable shipments was made the evening before; a few more scans were lost after that.
def unusable_list_stale(rng, ids, unusable, pages):
    rows = [row for row in timed(pages) if row["id"] not in unusable]
    patch(pages, {row["id"]: {"actual": "unknown"} for row in rng.sample(rows, rng.randint(2, 6))})


# Returned and lost parcels were moved to the archive, so neither the pages nor the ID list mention them.
def archived_everywhere(rng, ids, unusable, pages):
    rows = timed(pages)
    late = [row for row in rows if when(row["actual"]) > when(row["due"])]
    gone = {row["id"] for row in rng.sample(rows, rng.randint(2, 5))}
    gone |= {row["id"] for row in rng.sample(late, min(len(late), rng.randint(2, 6)))}
    ids[:] = [i for i in ids if i not in gone]
    unusable[:] = [i for i in unusable if i not in gone]
    return flow(pages, [row for row in all_rows(pages) if row["id"] not in gone])


# A parcel was scanned "delivered" too early, then corrected, and the export kept both scans.
def early_scan_kept(rng, ids, unusable, pages):
    rows = all_rows(pages)
    for row in rng.sample(timed(pages), rng.randint(3, 10)):
        early = when(row["actual"]) - timedelta(seconds=rng.randint(10 * 60, 5 * 3600))
        first = next(n for n, other in enumerate(rows) if other["id"] == row["id"])
        rows.insert(first + rng.randint(0, 1), {**row, "actual": stamp(early)})
    return flow(pages, rows)


# Where a scan was missing, the carrier's system closed the shipment by copying the promised time.
def missing_scan_filled(rng, ids, unusable, pages):
    rows = [row for row in timed(pages) if row["actual"] != row["due"]]
    patch(pages, {row["id"]: {"actual": row["due"]} for row in pick(rng, rows, 0.02, 0.07)})


# Harmless: a new version of the export library writes the same moments with milliseconds and +00:00.
def new_time_format(rng, ids, unusable, pages):
    tail = rng.choice([".000Z", "+00:00", ".000+00:00"])

    def fresh(text):
        return text[:-1] + tail if when(text) else text

    for page in pages:
        page["items"] = [{**row, "due": fresh(row["due"]), "actual": fresh(row["actual"])}
                         for row in page["items"]]


# Harmless: the carrier started to sell an express service and added a column for it.
def new_column(rng, ids, unusable, pages):
    patch(pages, {i: {"service": rng.choice(["standard", "standard", "standard", "express"])}
                  for i in by_id(pages)})


# Harmless: the export job lost its database connection, reconnected and wrote its last block again.
def block_sent_twice(rng, ids, unusable, pages):
    rows = all_rows(pages)
    end = rng.randrange(60, len(rows))
    return flow(pages, rows[:end] + rows[end - rng.randint(10, 50):])


FAULTS = {
    "one hub sends local time marked as UTC": (local_time_as_utc, True),
    "gateway error page instead of a page": (gateway_error, True),
    "export refreshed during the download": (refreshed_midway, True),
    "drivers tapped delivered later": (tapped_later, False),
    "rebooking overwrote the promised time": (promise_overwritten, False),
    "unusable list is a day old": (unusable_list_stale, True),
    "returned parcels archived everywhere": (archived_everywhere, False),
    "early scan kept beside the correction": (early_scan_kept, True),
    "missing scans filled with promised time": (missing_scan_filled, True),
    "harmless: times written in a new style": (new_time_format, True),
    "harmless: new service column": (new_column, True),
    "harmless: a block of rows sent twice": (block_sent_twice, True),
}

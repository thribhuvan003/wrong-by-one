"""Twelve kinds of realistic damage to a carrier's shipment export, written from the contract alone.

FAULTS maps a plain name to (function, visible). Each function is f(rng, ids, unusable, pages): it edits in place and
returns None, or returns a new list of pages in which some entries may be raw text. rng is the only source of randomness.
"""
from datetime import datetime, timedelta

FORMAT = "%Y-%m-%dT%H:%M:%SZ"
DAY = "2026-12-15"
EXPORTED = datetime(2026, 12, 17)


def parse(text):
    """The moment, or None for anything that is not a time in the contract's form."""
    try:
        return datetime.strptime(text, FORMAT)
    except (TypeError, ValueError):
        return None


def rewrite(pages, change):
    """Replace every row by change(copy of row). Repeats of a row stay repeats, because equal rows get equal changes."""
    for page in pages:
        page["items"] = [change(dict(row)) for row in page["items"]]


def usable(unusable, pages, wanted=lambda row: True):
    """One row per shipment with real times, due on the reported day if there are any such, in page order."""
    admitted = set(unusable)
    rows = {}
    for page in pages:
        for row in page["items"]:
            if row["id"] not in admitted and parse(row["due"]) and parse(row["actual"]) and wanted(row):
                rows.setdefault(row["id"], row)
    on_day = [row for row in rows.values() if row["due"].startswith(DAY)]
    return on_day or list(rows.values())


def set_actual(pages, new):
    """new maps shipment ID to its new `actual`, applied to every copy of the row."""
    def change(row):
        if row["id"] in new:
            row["actual"] = new[row["id"]]
        return row
    rewrite(pages, change)


def tail_lost(rng, ids, unusable, pages):
    """The export job hits a row or time limit; the last one or two pages are never written and the chain ends early."""
    del pages[-rng.randint(1, 2):]
    pages[-1]["next"] = None


def gateway_error(rng, ids, unusable, pages):
    """One request got a proxy's error page, and the downloader saved the body without looking at the status code."""
    out = list(pages)
    out[rng.randrange(len(out))] = (
        "<html>\r\n<head><title>502 Bad Gateway</title></head>\r\n<body>\r\n"
        "<center><h1>502 Bad Gateway</h1></center>\r\n<hr><center>nginx</center>\r\n</body>\r\n</html>\r\n")
    return out


def export_restarted(rng, ids, unusable, pages):
    """A fresh export replaced the old one while pages were being read; later pages carry newer corrections."""
    later = pages[rng.randrange(1, len(pages)):]
    for page in later:
        page["revision"] = "S2"
    rows = usable(unusable, later)
    new = {}
    for row in rng.sample(rows, min(len(rows), rng.randint(2, 6))):
        corrected = parse(row["actual"]) + timedelta(minutes=rng.randint(10, 180))
        new[row["id"]] = min(corrected, EXPORTED).strftime(FORMAT)
    set_actual(later, new)


def summer_offset(rng, ids, unusable, pages):
    """One hub's scanners use local time, and the converter to UTC still subtracts the summer offset in December."""
    hub = rng.choice(["North", "South"])

    def change(row):
        moment = parse(row["actual"])
        if row["hub"] == hub and moment:
            row["actual"] = (moment - timedelta(hours=1)).strftime(FORMAT)
        return row
    rewrite(pages, change)


def backdated(rng, ids, unusable, pages):
    """A dispatcher edits one late delivery so that it looks just in time."""
    late = usable(unusable, pages, lambda row: parse(row["actual"]) > parse(row["due"]))
    row = rng.choice(late or usable(unusable, pages, lambda row: row["actual"] != row["due"]))
    set_actual(pages, {row["id"]: (parse(row["due"]) - timedelta(minutes=rng.randint(1, 20))).strftime(FORMAT)})


def old_version_kept(rng, ids, unusable, pages):
    """An upsert ran as an insert: a corrected shipment is exported in both its old and its new version."""
    row = dict(rng.choice(usable(unusable, pages)))
    row["actual"] = (parse(row["actual"]) - timedelta(minutes=rng.randint(60, 720))).strftime(FORMAT)
    items = rng.choice(pages)["items"]
    items.insert(rng.randint(0, len(items)), row)


def spreadsheet_dates(rng, ids, unusable, pages):
    """Someone opened one page in a spreadsheet and saved it; times came back day first and without seconds."""
    def local(value):
        moment = parse(value)
        return moment.strftime("%d/%m/%Y %H:%M") if moment else value
    page = rng.choice(pages)
    rewrite([page], lambda row: dict(row, due=local(row["due"]), actual=local(row["actual"])))


def hub_codes(rng, ids, unusable, pages):
    """A warehouse system migration replaced hub names by site codes. The question does not use the hub."""
    codes = rng.choice([{"North": "NORTH", "South": "SOUTH"}, {"North": "N01", "South": "S01"},
                        {"North": "Hub North", "South": "Hub South"}])
    rewrite(pages, lambda row: dict(row, hub=codes.get(row["hub"], row["hub"])))


def lagging_replica(rng, ids, unusable, pages):
    """Rows and both lists were read from a database copy that was behind, so the newest shipments are in none of them."""
    gone = set(sorted(set(ids))[-rng.randint(10, 30):])
    ids[:] = [i for i in ids if i not in gone]
    unusable[:] = [i for i in unusable if i not in gone]
    for page in pages:
        page["items"] = [row for row in page["items"] if row["id"] not in gone]


def zero_date(rng, ids, unusable, pages):
    """An empty delivery time was stored as 0 and came out as the start of 1970 for a few shipments."""
    rows = usable(unusable, pages)
    chosen = rng.sample(rows, min(len(rows), rng.randint(1, 4)))
    set_actual(pages, {row["id"]: "1970-01-01T00:00:00Z" for row in chosen})


def good_rows_disowned(rng, ids, unusable, pages):
    """An over-strict clean-up rule put shipments with perfectly good rows on the list of unusable ones."""
    rows = usable(unusable, pages)
    unusable.extend(row["id"] for row in rng.sample(rows, min(len(rows), rng.randint(3, 10))))


def rows_resent(rng, ids, unusable, pages):
    """A retry after a timeout sent some rows a second time, word for word. The contract allows this."""
    start = rng.randrange(len(pages))
    rows = pages[start]["items"]
    again = [dict(row) for row in rng.sample(rows, min(len(rows), rng.randint(5, 20)))]
    pages[rng.randrange(start, len(pages))]["items"].extend(again)


FAULTS = {
    "last pages never written": (tail_lost, True),
    "error page saved as data": (gateway_error, True),
    "export restarted halfway": (export_restarted, True),
    "summer clock offset at one hub": (summer_offset, False),
    "late delivery backdated by hand": (backdated, False),
    "old version kept beside new": (old_version_kept, True),
    "page saved from a spreadsheet": (spreadsheet_dates, True),
    "hub names replaced by codes": (hub_codes, True),
    "newest shipments missing everywhere": (lagging_replica, False),
    "missing time stored as 1970": (zero_date, True),
    "good shipments listed as unusable": (good_rows_disowned, True),
    "rows sent twice word for word": (rows_resent, False),
}

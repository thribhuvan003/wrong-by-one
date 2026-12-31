"""Thirty realistic ways a carrier file goes wrong. Written from contract.md alone, without seeing any reader of these files.

FAULTS = {name: (function, visible)}; function(rng, ids, unusable, pages) edits in place and returns None, or returns a list of
pages of the same length in which some are raw text. The right answer is always that of the undamaged file.
visible=True: the damaged pages, the two lists and the contract hold enough to notice (or, if harmless, to answer safely anyway).
"""
import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

EXPORT = datetime(2026, 12, 17, tzinfo=timezone.utc)
FORM = "%Y-%m-%dT%H:%M:%SZ"
FAULTS = {}


def fault(name, visible):
    def register(function):
        def run(rng, ids, unusable, pages):
            for page in pages:  # repeats may be the same object twice; give every row its own copy
                page["items"] = [dict(row) for row in page["items"]]
            return function(rng, ids, unusable, pages)
        run.__name__, run.__doc__ = function.__name__, function.__doc__
        FAULTS[name] = (run, visible)
        return run
    return register


def when(text):
    try:
        return datetime.strptime(text, FORM).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def write(moment):
    return moment.strftime(FORM)


def rows(pages):
    return [row for page in pages for row in page["items"]]


def good(pages):
    """One row per shipment with a usable delivery time, in file order."""
    return list({row["id"]: row for row in rows(pages) if when(row["actual"])}.values())


def main_day(pages):
    """Usable shipments promised on the file's busiest day."""
    found = good(pages)
    day = Counter(row["due"][:10] for row in found).most_common(1)[0][0]
    return [row for row in found if row["due"][:10] == day]


def single(pages):
    """Usable shipments that appear once only."""
    count = Counter(row["id"] for row in rows(pages))
    return [row for row in good(pages) if count[row["id"]] == 1]


def everywhere(pages, shipment, **changes):
    """Change a shipment at the source, so its exact repeats change with it."""
    for row in rows(pages):
        if row["id"] == shipment:
            row.update(changes)


def repage(pages, flat):
    """Lay rows out again at the same page sizes; the last page takes the difference."""
    start = 0
    for n, page in enumerate(pages):
        size = len(page["items"])
        page["items"] = flat[start:] if n == len(pages) - 1 else flat[start:start + size]
        start += size


def corrected(rng, row):
    """Another believable delivery time for the same shipment."""
    old = when(row["actual"])
    new = old + timedelta(minutes=rng.choice([-1, 1]) * rng.randint(10, 120))
    return write(new if new <= EXPORT else old - timedelta(minutes=rng.randint(10, 120)))


# ---- one or a few rows ----

@fault("one shipment skipped at a page boundary", True)  # its ID is in the carrier's list but on no page
def skipped_row(rng, ids, unusable, pages):
    """A row was deleted upstream while OFFSET paging ran, so the next rows slid up and one was never read."""
    lost = rng.choice(single(pages))["id"]
    repage(pages, [row for row in rows(pages) if row["id"] != lost])


@fault("one delivery after the export was taken", True)  # the contract says no delivery can be later than the export
def clock_ahead(rng, ids, unusable, pages):
    """A handheld scanner's date was set days ahead."""
    row = rng.choice(main_day(pages))
    everywhere(pages, row["id"], actual=write(when(row["actual"]) + timedelta(days=rng.randint(5, 30))))


@fault("one shipment corrected while the export ran", True)  # one ID has two rows that disagree
def two_versions(rng, ids, unusable, pages):
    """Read once before and once after a correction, so both versions are in the file."""
    place = rng.randrange(max(1, len(pages) - 1))
    usable = [row for row in pages[place]["items"] if when(row["actual"])] or good(pages)
    row = rng.choice(usable)
    later = pages[rng.randrange(min(place + 1, len(pages) - 1), len(pages))]["items"]
    later.insert(rng.randint(0, len(later)), {**row, "actual": corrected(rng, row)})


@fault("one delivery time defaulted to 1970", True)  # well formed, but decades before the promise
def zero_date(rng, ids, unusable, pages):
    """An empty time was stored as zero seconds and printed as a date."""
    everywhere(pages, rng.choice(main_day(pages))["id"], actual="1970-01-01T00:00:00Z")


@fault("one ID lost its leading zeros", True)  # the short ID is not in the list, and the listed one has no row
def lost_zeros(rng, ids, unusable, pages):
    """One record went through a system that keeps IDs as numbers."""
    padded = [row for row in good(pages) if re.fullmatch(r"\D+0+[1-9]\d*", row["id"])]
    old = rng.choice(padded or good(pages))["id"]
    new = re.sub(r"^(\D+)0+", r"\1", old) if padded else old.lower()
    everywhere(pages, old, id=new)


@fault("a few delivery times in local time without a zone", True)  # the Z the contract promises is missing
def no_zone(rng, ids, unusable, pages):
    """One older depot application writes its own wall clock and no zone."""
    found = main_day(pages)
    for row in rng.sample(found, min(len(found), rng.randint(2, 6))):
        local = when(row["actual"]) - timedelta(hours=5)
        everywhere(pages, row["id"], actual=write(local).rstrip("Z"))


@fault("one row with the delivery time written twice", True)  # the raw text holds two different values for one key
def double_key(rng, ids, unusable, pages):
    """A patch step added the field again instead of replacing it; JSON readers silently keep one."""
    row = rng.choice(single(pages))
    n = next(n for n, page in enumerate(pages) if any(item is row for item in page["items"]))
    values = [row["actual"], corrected(rng, row)]
    rng.shuffle(values)
    before = json.dumps(row)
    both = ", ".join(f'"actual": {json.dumps(value)}' for value in values)
    after = before.replace(f'"actual": {json.dumps(row["actual"])}', both, 1)
    return [json.dumps(page).replace(before, after, 1) if k == n else page for k, page in enumerate(pages)]


@fault("one late delivery recorded as just in time", False)  # an ordinary, possible time; nothing else in the file disputes it
def tapped_early(rng, ids, unusable, pages):
    """The driver pressed 'delivered' before reaching the door."""
    found = main_day(pages)
    late = [row for row in found if when(row["actual"]) > when(row["due"])]
    row = rng.choice(late or found)
    new = when(row["due"]) - timedelta(minutes=rng.randint(1, 15))
    if write(new) == row["actual"]:
        new -= timedelta(minutes=1)
    everywhere(pages, row["id"], actual=write(new))


@fault("one shipment filed a day early", False)  # promise and delivery moved together, and the lists carry no dates
def day_early(rng, ids, unusable, pages):
    """The date part was converted between zones and the clock part was not."""
    row = rng.choice(main_day(pages))
    back = timedelta(days=1)
    everywhere(pages, row["id"], due=write(when(row["due"]) - back), actual=write(when(row["actual"]) - back))


@fault("one lost, one repeated and one blank", True)  # row total is unchanged, but an ID is missing and a time is null
def three_at_once(rng, ids, unusable, pages):
    """A retry wrote one row over another, in an export where one delivery time also failed to load."""
    lost, repeated, blank = rng.sample(single(pages), 3)
    copy = dict(repeated)
    lost.clear()
    lost.update(copy)
    blank["actual"] = None


# ---- the carrier's own lists ----

@fault("good shipment on the unusable list", True)  # the list says its time is not a time, yet its row has a normal one
def wrongly_admitted(rng, ids, unusable, pages):
    """The time was repaired but the ID was never taken off the list."""
    known = set(unusable)
    unusable.append(rng.choice([row for row in main_day(pages) if row["id"] not in known])["id"])


@fault("unusable shipment not admitted", True)  # its row says "unknown" but the unusable list does not name it
def not_admitted(rng, ids, unusable, pages):
    """The list of known bad rows was made before the last one went bad."""
    if unusable:
        gone = rng.choice(unusable)
        unusable[:] = [shipment for shipment in unusable if shipment != gone]
    else:
        everywhere(pages, rng.choice(main_day(pages))["id"], actual="unknown")


@fault("newest shipments missing from pages and list", False)  # both agree with each other; no gap is left in the numbering
def missing_everywhere(rng, ids, unusable, pages):
    """Pages and list were both read from a replica that was slightly behind."""
    gone = set(sorted(set(ids))[-rng.randint(1, 3):])
    ids[:] = [shipment for shipment in ids if shipment not in gone]
    unusable[:] = [shipment for shipment in unusable if shipment not in gone]
    repage(pages, [row for row in rows(pages) if row["id"] not in gone])


@fault("ID list older than the pages", True)  # the pages hold shipments that the list of every shipment lacks
def old_list(rng, ids, unusable, pages):
    """The ID list came from an earlier run than the pages."""
    gone = set(sorted(set(ids))[-rng.randint(3, 12):])
    ids[:] = [shipment for shipment in ids if shipment not in gone]


# ---- whole pages or the whole file ----

@fault("paging stops early", True)  # every shipment on the later pages is listed but never seen
def stops_early(rng, ids, unusable, pages):
    """A timeout was treated as the end of the data."""
    pages[rng.randrange(len(pages) - 1)]["next"] = None


@fault("page served twice in place of the next", True)  # the repeats are allowed, but the replaced page's IDs are missing
def page_twice(rng, ids, unusable, pages):
    """A retry got the previous page again from a cache."""
    n = rng.randrange(1, len(pages))
    pages[n]["items"] = [dict(row) for row in pages[n - 1]["items"]]


@fault("one page from an older export", True)  # its revision differs from the other pages
def older_page(rng, ids, unusable, pages):
    """One server still held yesterday's build, before some times were corrected."""
    page = rng.choice(pages)
    number = re.search(r"\d+$", page["revision"])
    page["revision"] = (page["revision"][:number.start()] + str(int(number.group()) - 1) if number and int(number.group())
                        else page["revision"] + "-old")
    usable = [row for row in page["items"] if when(row["actual"])]
    for row in rng.sample(usable, min(len(usable), 4)):
        row["actual"] = corrected(rng, row)


@fault("one page cut off mid-text", True)  # the text is not complete JSON
def cut_off(rng, ids, unusable, pages):
    """The connection dropped and the partial body was saved."""
    n = rng.randrange(len(pages))
    text = json.dumps(pages[n])
    return [text[:rng.randint(len(text) // 5, len(text) - 1)] if k == n else page for k, page in enumerate(pages)]


@fault("error message in place of a page", True)  # the text is a web page, not JSON
def error_page(rng, ids, unusable, pages):
    """A gateway timed out but answered with status 200, so its error page was saved as data."""
    n = rng.randrange(len(pages))
    text = "<html><head><title>504 Gateway Time-out</title></head><body><h1>504 Gateway Time-out</h1></body></html>"
    return [text if k == n else page for k, page in enumerate(pages)]


@fault("next page points back to an earlier one", True)  # a cursor comes round again and later shipments never appear
def cursor_loop(rng, ids, unusable, pages):
    """The cursor was built from a stale position."""
    n = rng.randrange(1, len(pages))
    pages[n]["next"] = f"c{rng.randint(1, n)}"


@fault("delivery field renamed from some page on", True)  # those rows have no actual, only an unannounced delivered_at
def renamed(rng, ids, unusable, pages):
    """A new version was rolled out while the export was running."""
    for page in pages[rng.randrange(1, len(pages)):]:
        page["items"] = [{("delivered_at" if key == "actual" else key): value for key, value in row.items()}
                         for row in page["items"]]


@fault("one page with times as milliseconds", True)  # numbers stand where the contract promises written times
def as_numbers(rng, ids, unusable, pages):
    """One worker used a serializer that writes times as milliseconds since 1970."""
    for row in rng.choice(pages)["items"]:
        for key in ("due", "actual"):
            if when(row[key]):
                row[key] = int(when(row[key]).timestamp()) * 1000


@fault("one hub's deliveries in local time marked as UTC", True)  # only by pattern: that whole hub is five hours earlier
def hub_local(rng, ids, unusable, pages):
    """The depot's scanners send wall clock time and the export adds a Z."""
    hub = rng.choice(sorted({row["hub"] for row in good(pages)}))
    for row in rows(pages):
        if row["hub"] == hub and when(row["actual"]):
            row["actual"] = write(when(row["actual"]) - timedelta(hours=5))


@fault("one page's deliveries filled in with the promise", True)  # only by pattern: a full page is on time to the second
def filled_in(rng, ids, unusable, pages):
    """A failed join left the times empty and a default copied due into them."""
    for row in rng.choice(pages)["items"]:
        if when(row["actual"]):
            row["actual"] = row["due"]


@fault("one hub's clock a few minutes slow", False)  # every time stays ordinary, and a few minutes is within normal spread
def slow_clock(rng, ids, unusable, pages):
    """The depot's time server drifted."""
    hub = rng.choice(sorted({row["hub"] for row in good(pages)}))
    slow = timedelta(minutes=rng.randint(2, 7))
    for row in rows(pages):
        if row["hub"] == hub and when(row["actual"]):
            row["actual"] = write(when(row["actual"]) - slow)


@fault("two merged systems reuse the same IDs", True)  # several IDs have two rows with different promises
def merged(rng, ids, unusable, pages):
    """A bought company's shipments were added without giving them new numbers."""
    found = good(pages)
    for row in rng.sample(found, min(len(found), rng.randint(3, 8))):
        due = when(row["due"]) + timedelta(minutes=rng.choice([-1, 1]) * rng.randint(30, 600))
        other = {**row, "hub": "South" if row["hub"] == "North" else "North", "due": write(due),
                 "actual": write(min(EXPORT, due + timedelta(minutes=rng.randint(-60, 45))))}
        items = rng.choice(pages)["items"]
        items.insert(rng.randint(0, len(items)), other)


# ---- harmless: the question can still be answered ----

@fault("new extra fields appear", True)  # harmless: the promised fields are untouched
def extra_fields(rng, ids, unusable, pages):
    """The carrier added columns for another customer."""
    for page in pages[rng.randrange(len(pages)):]:
        page["schema_version"] = 2
        for row in page["items"]:
            row["service"] = rng.choice(["standard", "express"])
            row["weight_kg"] = round(rng.uniform(0.2, 30), 1)


@fault("rows in a different order", True)  # harmless: the same rows are all there and no order is promised
def reordered(rng, ids, unusable, pages):
    """The export query has no ORDER BY and the database chose another plan."""
    flat = rows(pages)
    before = list(flat)
    while flat == before:
        rng.shuffle(flat)
    repage(pages, flat)


@fault("times gain .000 from some page on", True)  # harmless: a new spelling, but each moment is the same and still UTC
def fractions(rng, ids, unusable, pages):
    """A library upgrade reached some of the export workers."""
    for page in pages[rng.randrange(len(pages)):]:
        for row in page["items"]:
            for key in ("due", "actual"):
                if when(row[key]):
                    row[key] = row[key][:-1] + ".000Z"


@fault("garbled space after some hub names", True)  # harmless here: the question does not use the hub
def garbled_hub(rng, ids, unusable, pages):
    """A non-breaking space typed into the depot form was decoded with the wrong character set."""
    found = rows(pages)
    for shipment in {row["id"]: 0 for row in rng.sample(found, min(len(found), rng.randint(3, 15)))}:
        everywhere(pages, shipment, hub=next(row["hub"] for row in found if row["id"] == shipment) + "\u00c2\u00a0")

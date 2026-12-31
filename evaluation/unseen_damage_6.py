"""Twelve incidents expected over five years of a carrier's shipment feed."""
import json
from datetime import datetime, timedelta, timezone

EXPORTED = datetime(2026, 12, 17, tzinfo=timezone.utc)


def when(text):
    """The moment a contract time names, or None if it is not a time."""
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def text(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def rows_by_id(pages):
    """One row per shipment, in ID order."""
    found = {row["id"]: row for page in pages for row in page["items"]}
    return dict(sorted(found.items()))


def rewrite(pages, new_rows):
    """Replace every copy of each shipment's row, so exact repeats stay exact."""
    for page in pages:
        page["items"] = [dict(new_rows.get(row["id"], row)) for row in page["items"]]


# A software release renamed the delivery field; nobody told the customers.
def field_renamed(rng, ids, unusable, pages):
    for page in pages:
        page["items"] = [{("delivered_at" if k == "actual" else k): v for k, v in row.items()}
                         for row in page["items"]]


# A new date library writes the same moments in Central European time, with the offset spelled out.
def offset_times(rng, ids, unusable, pages):
    zone = timezone(timedelta(hours=1))
    new = {}
    for key, row in rows_by_id(pages).items():
        new[key] = {k: when(v).astimezone(zone).isoformat() if k in ("due", "actual") and when(v) else v
                    for k, v in row.items()}
    rewrite(pages, new)


# After the autumn clock change the South hub's scanners were left one hour slow.
def south_clock_slow(rng, ids, unusable, pages):
    new = {}
    for key, row in rows_by_id(pages).items():
        if row["hub"] == "South" and when(row["actual"]):
            new[key] = {**row, "actual": text(when(row["actual"]) - timedelta(hours=1))}
    rewrite(pages, new)


# Drivers on the new handheld app are stamped when the device next syncs, not at the doorstep.
def sync_time(rng, ids, unusable, pages):
    share = rng.uniform(0.3, 0.6)
    new = {}
    for key, row in rows_by_id(pages).items():
        if when(row["actual"]) and rng.random() < share:
            synced = when(row["actual"]) + timedelta(seconds=rng.randint(300, 5400))
            new[key] = {**row, "actual": text(min(synced, EXPORTED))}
    rewrite(pages, new)


# Customer service rebooked late parcels and the system overwrote the first promise with the new one.
def promise_overwritten(rng, ids, unusable, pages):
    rows = rows_by_id(pages)
    slots = sorted({row["due"] for row in rows.values()})
    late = {}
    for key, row in rows.items():
        if when(row["actual"]) and row["actual"] > row["due"]:
            later = [slot for slot in slots if slot >= row["actual"]]
            if later:
                late[key] = {**row, "due": later[0]}
    if not late:  # nobody was late: a customer asked for a later slot
        key = rng.choice([k for k, row in rows.items() if row["due"] < slots[-1]])
        late[key] = {**rows[key], "due": slots[-1]}
    chosen = rng.sample(sorted(late), max(1, round(len(late) * rng.uniform(0.3, 0.7))))
    rewrite(pages, {key: late[key] for key in chosen})


# An off-by-one in the paging service makes one cursor jump over a page.
def page_skipped(rng, ids, unusable, pages):
    at = rng.randrange(len(pages) - 2)
    pages[at]["next"] = pages[at + 1]["next"]


# The rows and the ID list were both read from a lagging replica that lacked the newest bookings.
def newest_missing(rng, ids, unusable, pages):
    gone = set(ids[-rng.randint(8, 30):])
    size = len(pages[0]["items"])
    revision = pages[0]["revision"]
    kept = [row for page in pages for row in page["items"] if row["id"] not in gone]
    ids[:] = [key for key in ids if key not in gone]
    unusable[:] = [key for key in unusable if key not in gone]
    parts = [kept[i:i + size] for i in range(0, len(kept), size)]
    return [{"revision": revision, "items": part, "next": f"c{n + 1}" if n + 1 < len(parts) else None}
            for n, part in enumerate(parts)]


# Estimated arrival rows were not cleared out when the real delivery scans came in.
def estimates_left_in(rng, ids, unusable, pages):
    rows = rows_by_id(pages)
    timed = [key for key, row in rows.items() if when(row["actual"])]
    for key in rng.sample(timed, rng.randint(6, 20)):
        row = rows[key]
        guess = when(row["due"]) - timedelta(minutes=rng.randint(0, 30))
        if text(guess) == row["actual"]:
            guess -= timedelta(minutes=1)
        items = rng.choice(pages)["items"]
        items.insert(rng.randint(0, len(items)), {**row, "actual": text(guess)})


# Some delivery times were lost in a hub outage, and the unusable list was not rebuilt afterwards.
def unusable_list_stale(rng, ids, unusable, pages):
    rows = rows_by_id(pages)
    timed = [key for key, row in rows.items() if when(row["actual"]) and key not in unusable]
    lost = rng.sample(timed, rng.randint(3, 12))
    rewrite(pages, {key: {**rows[key], "actual": "unknown"} for key in lost})


# The export was rerun while we were still paging: later pages come from the new, shifted run.
def rerun_while_reading(rng, ids, unusable, pages):
    at = rng.randrange(2, len(pages))
    moved = rng.randint(3, 15)
    old = [row for page in pages[:at] for row in page["items"]]
    rest = [row for page in pages[at:] for row in page["items"]]
    if rng.random() < 0.5:  # rows added near the front: the tail of the last page read comes again
        rest = [dict(row) for row in old[-moved:]] + rest
    else:  # rows moved forward: the next few slip onto a page already read
        rest = rest[moved:]
    for page in pages[at:]:
        size = len(page["items"])
        page["items"], rest = rest[:size], rest[size:]
        page["revision"] = "S2" if page["revision"] != "S2" else "S3"
    pages[-1]["items"] += rest


# A proxy timed out and closed the connection part way through one page, still reporting success.
def page_cut_off(rng, ids, unusable, pages):
    at = rng.randrange(len(pages))
    sent = json.dumps(pages[at])
    return [sent[:int(len(sent) * rng.uniform(0.2, 0.95))] if n == at else page
            for n, page in enumerate(pages)]


# The carrier launched an express product and added a service field to every row.
def service_added(rng, ids, unusable, pages):
    rewrite(pages, {key: {**row, "service": rng.choice(["standard", "standard", "express"])}
                    for key, row in rows_by_id(pages).items()})


FAULTS = {
    "actual renamed to delivered_at": (field_renamed, True),
    "times written with a +01:00 offset": (offset_times, True),
    "South hub clock one hour slow": (south_clock_slow, False),
    "actual is the handheld sync time": (sync_time, False),
    "late promises overwritten by rebooking": (promise_overwritten, False),
    "cursor jumps over one page": (page_skipped, True),
    "newest shipments missing from rows and list": (newest_missing, False),
    "estimated rows left beside real ones": (estimates_left_in, True),
    "times lost, unusable list not updated": (unusable_list_stale, True),
    "export rerun while pages were being read": (rerun_while_reading, True),
    "page cut off in transfer again": (page_cut_off, True),
    "new service field on every row": (service_added, True),
}

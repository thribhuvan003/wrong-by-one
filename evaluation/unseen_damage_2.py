"""Realistic damage for a carrier's shipment feed, written from the feed contract alone.

FAULTS maps a plain name to (function, visible). Each function gets (rng, ids, unusable, pages), edits them in place and
returns None, or returns a new list of pages in which some entries are raw text. The right answer is always the one from
the undamaged file. visible=False means no rule in the contract is broken, so nothing in the data gives the change away.
"""

import copy
import json
from datetime import datetime, timedelta

FORM = "%Y-%m-%dT%H:%M:%SZ"
EXPORTED = datetime(2026, 12, 17)


# ---- helpers

def _time(value):
    """The moment a contract-style string stands for, or None."""
    if not isinstance(value, str) or len(value) != 20:
        return None
    try:
        return datetime.strptime(value, FORM)
    except ValueError:
        return None


def _text(moment):
    return moment.strftime(FORM)


def _own_rows(pages):
    """Give every page its own copy of each row; the same row object may sit in two places."""
    for page in pages:
        page["items"] = [dict(row) for row in page["items"]]


def _rows(pages):
    return [row for page in pages for row in page["items"]]


def _good(unusable, pages):
    """One row for each usable shipment with two proper times, in file order."""
    found = {}
    for row in _rows(pages):
        if row["id"] not in unusable and _time(row["due"]) and _time(row["actual"]):
            found.setdefault(row["id"], row)
    return list(found.values())


def _pick(rng, rows, low, high):
    return rng.sample(rows, min(len(rows), rng.randint(low, high)))


def _set(pages, shipment, **values):
    """Change every copy of one shipment alike, as a change at the source would."""
    for row in _rows(pages):
        if row["id"] == shipment:
            row.update(values)


# ---- changes that break no rule

def delivery_time_mistyped(rng, ids, unusable, pages):
    """A clerk retypes one delivery time and gets one digit wrong; the result is still a sensible time."""
    _own_rows(pages)
    rows = _good(unusable, pages)
    rng.shuffle(rows)
    fallback = None
    for row in rows:
        options = []
        for place in (9, 11, 12, 14, 15):  # last digit of the day, then hours and minutes
            for digit in "0123456789":
                typed = row["actual"][:place] + digit + row["actual"][place + 1:]
                moment = _time(typed)
                if typed != row["actual"] and moment and EXPORTED - timedelta(days=4) < moment <= EXPORTED:
                    options.append(typed)
        crossing = [t for t in options if (t <= row["due"]) != (row["actual"] <= row["due"])]
        if crossing:
            _set(pages, row["id"], actual=rng.choice(crossing))
            return
        if options and fallback is None:
            fallback = (row["id"], rng.choice(options))
    if fallback:
        _set(pages, fallback[0], actual=fallback[1])


def one_hub_in_local_time(rng, ids, unusable, pages):
    """One hub's scanners write local clock time but still put a Z on the end."""
    _own_rows(pages)
    hub = rng.choice(["North", "South"])
    rows = [r for r in _rows(pages) if r["hub"] == hub and _time(r["actual"])]
    if not rows:
        return
    latest = max(_time(r["actual"]) for r in rows)
    hours = rng.choice([h for h in (-6, -5, -1, 1, 2) if latest + timedelta(hours=h) <= EXPORTED])
    for row in rows:
        row["actual"] = _text(_time(row["actual"]) + timedelta(hours=hours))


def morning_and_afternoon_mixed_up(rng, ids, unusable, pages):
    """A few times pass through a 12-hour clock and come back in the wrong half of the day."""
    _own_rows(pages)
    for row in _pick(rng, _good(unusable, pages), 2, 6):
        moment = _time(row["actual"])
        wrong = moment + timedelta(hours=-12 if moment.hour >= 12 else 12)
        if wrong > EXPORTED:
            wrong = moment - timedelta(hours=12)
        _set(pages, row["id"], actual=_text(wrong))


def due_and_actual_swapped(rng, ids, unusable, pages):
    """One or two shipments keyed in by hand have the two times in each other's box."""
    _own_rows(pages)
    rows = [r for r in _good(unusable, pages) if r["due"] != r["actual"] and _time(r["due"]) <= EXPORTED]
    for row in _pick(rng, rows, 1, 2):
        _set(pages, row["id"], due=row["actual"], actual=row["due"])


def promise_moved_to_next_day(rng, ids, unusable, pages):
    """Someone at the carrier quietly gives a few shipments one more day."""
    _own_rows(pages)
    for row in _pick(rng, _good(unusable, pages), 1, 3):
        _set(pages, row["id"], due=_text(_time(row["due"]) + timedelta(days=1)))


def shipments_purged_everywhere(rng, ids, unusable, pages):
    """A clean-up job deletes a few shipments before both the pages and the ID list are written."""
    _own_rows(pages)
    gone = {row["id"] for row in _pick(rng, _good(unusable, pages), 1, 4)}
    ids[:] = [i for i in ids if i not in gone]
    for page in pages:
        page["items"] = [row for row in page["items"] if row["id"] not in gone]


# ---- changes that do not touch the question

def rows_in_another_order(rng, ids, unusable, pages):
    """The database returns the rows of some pages in a different order."""
    for page in rng.sample(pages, rng.randint(1, len(pages))):
        items = list(page["items"])
        rng.shuffle(items)
        page["items"] = items


def pages_overlap(rng, ids, unusable, pages):
    """The last few rows of one page come again, word for word, at the top of the next."""
    _own_rows(pages)
    if len(pages) < 2:
        return
    at = rng.randrange(1, len(pages))
    repeated = pages[at - 1]["items"][-rng.randint(1, 5):]
    pages[at]["items"][:0] = [dict(row) for row in repeated]


def extra_columns_after_upgrade(rng, ids, unusable, pages):
    """New carrier software adds two columns to every row."""
    _own_rows(pages)
    extra = {}
    for row in _rows(pages):
        if row["id"] not in extra:
            extra[row["id"]] = {"weight_kg": round(rng.uniform(0.2, 30), 1), "service": rng.choice(["std", "express"])}
        row.update(extra[row["id"]])


def hub_names_recoded(rng, ids, unusable, pages):
    """The hubs get new codes; nothing else moves."""
    _own_rows(pages)
    codes = rng.choice([{"North": "NORTH", "South": "SOUTH"}, {"North": "N", "South": "S"},
                        {"North": "North Hub", "South": "South Hub"}])
    for row in _rows(pages):
        row["hub"] = codes.get(row["hub"], row["hub"])


# ---- damage that contradicts the lists or the contract

def one_shipment_left_out(rng, ids, unusable, pages):
    """One shipment on the ID list never makes it into the pages."""
    _own_rows(pages)
    for lost in _pick(rng, _good(unusable, pages), 1, 1):
        for page in pages:
            page["items"] = [row for row in page["items"] if row["id"] != lost["id"]]


def page_cut_off_in_transfer(rng, ids, unusable, pages):
    """The connection drops and one page is saved only part way through."""
    at = rng.randrange(len(pages))
    text = json.dumps(pages[at])
    out = list(pages)
    out[at] = text[:rng.randint(len(text) // 5, len(text) - 2)]
    return out


def gateway_error_saved_as_page(rng, ids, unusable, pages):
    """A busy server answers one request with an error, and the error is saved as the page."""
    out = list(pages)
    out[rng.randrange(len(pages))] = rng.choice([
        "<html>\r\n<head><title>504 Gateway Time-out</title></head>\r\n<body>\r\n<center><h1>504 Gateway Time-out</h1>"
        "</center>\r\n</body>\r\n</html>\r\n",
        '{"error": {"code": 429, "message": "Too many requests, retry after 30 seconds"}}',
        "",
    ])
    return out


def earlier_page_sent_again(rng, ids, unusable, pages):
    """A cache answers a request for one page with the page before it."""
    if len(pages) < 2:
        return
    at = rng.randrange(1, len(pages))
    earlier = copy.deepcopy(pages[at - 1])
    pages[at].clear()
    pages[at].update(earlier)


def two_versions_of_a_shipment(rng, ids, unusable, pages):
    """A delivery time is corrected while the export runs, so the old and the new row are both in the file."""
    _own_rows(pages)
    for row in _pick(rng, _good(unusable, pages), 1, 2):
        moment = _time(row["actual"])
        shift = timedelta(minutes=rng.choice([7, 15, 40, 90, 240]))
        other = moment + shift if rng.random() < 0.5 and moment + shift <= EXPORTED else moment - shift
        items = rng.choice(pages)["items"]
        items.insert(rng.randint(0, len(items)), dict(row, actual=_text(other)))


def shipment_id_retyped_wrongly(rng, ids, unusable, pages):
    """One ID is retyped by hand: a letter O for a zero, a small letter, or a stray space."""
    _own_rows(pages)
    for row in _pick(rng, _good(unusable, pages), 1, 1):
        old = row["id"]
        ways = [w for w in (old.replace("0", "O", 1), old.lower(), old + " ") if w != old]
        _set(pages, old, id=rng.choice(ways))


def one_page_from_a_later_export(rng, ids, unusable, pages):
    """The export is run again half way through a download; one page comes from the new run, with a few times updated."""
    _own_rows(pages)
    page = rng.choice(pages)
    page["revision"] = "S2"
    rows = [r for r in page["items"] if r["id"] not in unusable and _time(r["actual"])]
    for row in _pick(rng, rows, 1, 5):
        row["actual"] = _text(_time(row["actual"]) - timedelta(minutes=rng.randint(5, 180)))


def delivery_dated_after_the_export(rng, ids, unusable, pages):
    """One or two delivery dates have a slip in the year or month and land after the export was taken."""
    _own_rows(pages)
    for row in _pick(rng, _good(unusable, pages), 1, 2):
        moment = _time(row["actual"])
        slips = [moment.replace(year=2027), moment + timedelta(days=10)]
        slip = rng.choice(slips)
        _set(pages, row["id"], actual=_text(slip if slip > EXPORTED else slips[0]))


def unusable_list_out_of_date(rng, ids, unusable, pages):
    """The list of unusable shipments is from another day: one is missing from it, or one healthy shipment is on it."""
    _own_rows(pages)
    healthy = _good(unusable, pages)
    if unusable and rng.random() < 0.6:
        unusable.remove(rng.choice(unusable))
    elif healthy:
        unusable.append(rng.choice(healthy)["id"])


def spreadsheet_rewrote_some_times(rng, ids, unusable, pages):
    """A few rows were opened in a spreadsheet, which saved their times in its own style."""
    _own_rows(pages)
    style = rng.choice(["%d/%m/%Y %H:%M", "%m/%d/%Y %I:%M:%S %p", "%Y-%m-%d %H:%M:%S", "%H:%M.0"])
    columns = rng.choice([["actual"], ["due", "actual"]])
    for row in _pick(rng, _good(unusable, pages), 1, 8):
        _set(pages, row["id"], **{c: _time(row[c]).strftime(style) for c in columns})


FAULTS = {
    "delivery time mistyped": (delivery_time_mistyped, False),
    "one hub in local time": (one_hub_in_local_time, False),
    "morning and afternoon mixed up": (morning_and_afternoon_mixed_up, False),
    "due and actual swapped": (due_and_actual_swapped, False),
    "promise moved to next day": (promise_moved_to_next_day, False),
    "shipments purged everywhere": (shipments_purged_everywhere, False),
    "rows in another order": (rows_in_another_order, True),
    "pages overlap": (pages_overlap, True),
    "extra columns after upgrade": (extra_columns_after_upgrade, True),
    "hub names recoded": (hub_names_recoded, True),
    "one shipment left out": (one_shipment_left_out, True),
    "page cut off in transfer": (page_cut_off_in_transfer, True),
    "gateway error saved as page": (gateway_error_saved_as_page, True),
    "earlier page sent again": (earlier_page_sent_again, True),
    "two versions of a shipment": (two_versions_of_a_shipment, True),
    "shipment id retyped wrongly": (shipment_id_retyped_wrongly, True),
    "one page from a later export": (one_page_from_a_later_export, True),
    "delivery dated after the export": (delivery_dated_after_the_export, True),
    "unusable list out of date": (unusable_list_out_of_date, True),
    "spreadsheet rewrote some times": (spreadsheet_rewrote_some_times, True),
}

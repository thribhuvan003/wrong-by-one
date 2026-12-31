"""Ways the carrier's second file can go wrong, for the playground. Each starts from the same good file."""
import copy
import json

from .source import ImpatientSource, load_l1


def _undamaged():
    """S2 with the delivery field still under its old name, so each damage can be seen on its own."""
    pages = [copy.deepcopy(page["body"]) for page in load_l1()["pages"]["S2"]]
    for page in pages:
        page["items"] = [{("actual" if key == "delivered_at" else key): value for key, value in item.items()} for item in page["items"]]
    return pages


def _rename(pages):
    for page in pages:
        page["items"] = [{("delivered_at" if key == "actual" else key): value for key, value in item.items()} for item in page["items"]]


# id, label, damage, whether the carrier's documents announce it
DAMAGE = [
    ("none", "Nothing goes wrong", lambda pages: None, False),
    ("lost", "A late parcel goes missing", lambda pages: pages[1]["items"].pop(), False),
    ("twice", "A parcel is sent twice, with two times", lambda pages: pages[1]["items"][0].update(actual="2026-12-15T11:50:00Z"), False),
    ("stranger", "A parcel is swapped for a stranger", lambda pages: pages[1]["items"][2].update(id="X99", actual="2026-12-15T14:40:00Z"), False),
    ("garbled", "A time is garbled", lambda pages: pages[1]["items"][2].update(actual="15:20 ish"), False),
    ("loop", "The pages never end", lambda pages: pages[1].update(next="s2b"), False),
    ("renamed", "A field is renamed", _rename, True),
    ("silent", "A field is renamed without notice", _rename, False),
]


def _text(page):
    rows = ",\n".join("  " + json.dumps(item) for item in page["items"])
    return f'{{"revision": {json.dumps(page["revision"])}, "next": {json.dumps(page["next"])}, "items": [\n{rows}\n]}}'


def presets():
    result = []
    for name, label, damage, notice in DAMAGE:
        pages = _undamaged()
        damage(pages)
        result.append({"id": name, "label": label, "pages": [_text(page) for page in pages], "notice": notice})
    return result


def many(lost):
    """A bigger file: 400 parcels, 284 on time. `lost` late ones are missing from the pages but still on the carrier's list."""
    parcels = [{"id": f"P{n:03}", "hub": "North" if n % 2 else "South", "due": "2026-12-15T12:00:00Z",
                "actual": f"2026-12-15T{11 if n * 71 % 100 < 71 else 13}:{n % 60:02}:00Z"} for n in range(400)]
    late = [p["id"] for p in parcels if p["actual"] > p["due"]]
    gone = [late[n * 37 % len(late)] for n in range(8)]
    sent = [p for p in parcels if p["id"] not in gone[:lost]]
    data = load_l1()
    data["index"]["S1"].update(advertised_ids=[p["id"] for p in parcels], permitted_reject_ids=[])
    data["pages"]["S1"] = [{"cursor": cursor, "body": {"revision": "S1", "items": sent[start:start + 100], "next": after}}
                           for start, cursor, after in ((0, None, "2"), (100, "2", "3"), (200, "3", "4"), (300, "4", None))]
    return ImpatientSource(data), parcels, gone


def carrier(pages, notice):
    """The made-up carrier: S1 as published, S2 as the visitor left it."""
    data = load_l1()
    data["pages"]["S2"] = [{"cursor": cursor, "body": text} for cursor, text in zip((None, "s2b"), pages)]
    if not notice:
        data["docs"]["active"]["S2"] = data["docs"]["active"]["S1"]
    return ImpatientSource(data)

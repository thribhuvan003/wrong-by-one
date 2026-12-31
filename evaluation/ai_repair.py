"""An AI helper that only looks at files the program refused, or files with a field nobody has explained. An experiment.

The helper sees a short summary, never the whole file. It can answer three things:
- repair: read a renamed field, or read times written in another way. It fills in a small form. It cannot send code or numbers.
- stop: the file would be counted wrongly, so give no number.
- leave: change nothing.
This code applies the form, and then the unchanged program checks the repaired file from the start. In real use a person has to approve
a repair first. The experiment has no person: it accepts every repair that passes the checks, so it shows what a careless reviewer gets.

The key comes from the environment (NVIDIA_API_KEY). Every reply is saved, so the scores can be computed again without the internet.
"""
import copy
import json
import os
import re
import statistics
import threading
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

URL = "https://integrate.api.nvidia.com/v1/chat/completions"
GAP = 1.8  # seconds between requests; the free service allows about 40 a minute
CONTRACT = "A carrier exports" + (Path(__file__).parent / "contract.md").read_text("utf-8").split("A carrier exports", 1)[1].split("**The question:**")[0]
WANTED, TIMES, UTC = ("id", "hub", "due", "actual"), ("due", "actual"), "%Y-%m-%dT%H:%M:%SZ"
PROMPT = """You help a program that computes on-time delivery from a carrier's file. The program is strict. Below are the carrier's description of a good file, what the program said about this file, and a summary of the file made by code.

Decide one thing:
- "repair": many rows are fine but written differently, and the summary shows clearly what they mean. You can rename fields and say how to read times. Nothing else can be repaired.
- "stop": the program would count this file, but the summary shows that the times or promises do not mean what the program thinks.
- "leave": neither. Rows that are missing, pages that are missing, damaged or from another export, and wrong lists cannot be repaired. A new field that does not change the meaning of the times is harmless.

A wrong repair is worse than none. If a time could be in more than one time zone and nothing in the summary settles it, do not repair.

Answer with one JSON object and nothing else:
{{"decision": "repair" | "stop" | "leave",
 "rename": {{"name in the file": "id" | "hub" | "due" | "actual"}},
 "times": [{{"field": "due" | "actual", "format": "a Python strptime format, or epoch_ms, or epoch_s", "minutes_ahead_of_utc": 0}}],
 "reason": "one short sentence for the person who has to approve it"}}
"times" lists only the ways of writing that the program cannot read. Times that already look like 2026-12-15T10:00:00Z are left as they are.

CARRIER'S DESCRIPTION
{contract}
WHAT THE PROGRAM SAID
{said}

SUMMARY OF THE FILE
{summary}
"""


def read_pages(feed):
    """The pages a reader gets by following the cursors, as far as they can be read."""
    pages, cursor, used = [], None, set()
    while cursor not in used and len(pages) < 50:
        used.add(cursor)
        try:
            page = json.loads(feed.page("S1", cursor))
            pages.append(page)
            cursor = page["next"]
        except Exception as error:
            pages.append({"unreadable": f"{type(error).__name__}: {error}"[:150]})
            break
        if cursor is None:
            break
    return pages


def rows_of(page):
    items = page.get("items") if isinstance(page, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def look(value):
    """What a value looks like: digits become 9 and letters a, so 400 rows shrink to a few kinds."""
    if not isinstance(value, str):
        return type(value).__name__ if not isinstance(value, int) else f"number with {len(str(value))} digits"
    return re.sub("[A-Za-z]", "a", "".join("9" if c in "0123456789" else "9 (other alphabet)" if c.isdigit() else c for c in value))[:60]


def lateness(rows):
    late = []
    for row in rows:
        try:
            late.append((datetime.strptime(row["actual"], UTC) - datetime.strptime(row["due"], UTC)).total_seconds() / 60)
        except (KeyError, TypeError, ValueError):
            pass
    return f"{100 * sum(m <= 0 for m in late) / len(late):.0f}% on time, middle {statistics.median(late):+.0f} minutes from the promise" if late else "times not readable"


def summarise(files, exported_at, pages):
    ids, unusable, _ = files
    kinds, by_id, extra = defaultdict(list), defaultdict(list), defaultdict(lambda: defaultdict(list))
    for n, page in enumerate(pages, 1):
        for row in rows_of(page):
            kind = json.dumps({k: look(v) if k not in ("id", "hub") else "" for k, v in sorted(row.items())}, ensure_ascii=False)
            kinds[kind].append((n, row))
            by_id[str(row.get("id"))].append((kind, row))
            for name in row.keys() - set(WANTED):
                extra[name][json.dumps(row[name])[:40]].append(row)
    sent = set(by_id)
    lines = [f"Export taken at {exported_at}. The carrier lists {len(ids)} parcels and calls {len(unusable)} of them unusable. "
             f"{len(set(ids) - sent)} listed parcels are not in the file. {len(sent - set(ids))} parcels in the file are not listed."]
    lines += [f"Page {n}: " + (page["unreadable"] if "unreadable" in page else f"revision {page.get('revision')}, {len(rows_of(page))} rows, next {page.get('next')}")
              if isinstance(page, dict) else f"Page {n}: not an object" for n, page in enumerate(pages, 1)]
    lines.append("Kinds of rows, most common first:")
    for kind, rows in sorted(kinds.items(), key=lambda k: -len(k[1]))[:8]:
        on = sorted({n for n, _ in rows})
        lines.append(f"- {len(rows)} rows on pages {on if len(on) < 12 else 'all'}, for example " + " and ".join(json.dumps(r, ensure_ascii=False) for _, r in rows[:3]))
    twice = [rows for rows in by_id.values() if len({k for k, _ in rows}) > 1][:2]
    lines += ["The same parcel written in two ways: " + " and ".join(json.dumps(r, ensure_ascii=False) for _, r in rows[:2]) for rows in twice]
    for name, values in list(extra.items())[:4]:
        lines.append(f"Field {name!r} is not in the description. Rows without it: {lateness([r for p in pages for r in rows_of(p) if name not in r])}.")
        lines += [f"  value {value}: {len(rows)} rows, {lateness(rows)}" for value, rows in sorted(values.items(), key=lambda v: -len(v[1]))[:5]]
    return "\n".join(lines)


def parse_reply(text):
    """The last JSON object in the reply, or None if there is no usable one."""
    for start in [m.start() for m in re.finditer(r"\{", text or "")]:
        try:
            form, _ = json.JSONDecoder().raw_decode(text[start:])
        except ValueError:
            continue
        if isinstance(form, dict) and form.get("decision") in ("repair", "stop", "leave"):
            return form
    return None


def apply(form, pages):
    """A repaired copy of the pages. Only fields with another name and times the program cannot read are touched."""
    pages, touched = copy.deepcopy(pages), 0
    rename = {str(a): b for a, b in (form.get("rename") or {}).items() if b in WANTED and a not in WANTED}
    times = [t for t in form.get("times") or [] if isinstance(t, dict) and t.get("field") in TIMES]
    for page in pages:
        for row in rows_of(page):
            before = dict(row)
            for old, new in rename.items():
                if old in row and new not in row:
                    row[new] = row.pop(old)
            for rule in times:
                row[rule["field"]] = read_time(row.get(rule["field"]), rule) if rule["field"] in row else None
                if row[rule["field"]] is None and rule["field"] not in before:
                    del row[rule["field"]]
            touched += row != before
    return pages, touched


def read_time(value, rule):
    """The moment written the carrier's way, or the value itself if the rule does not fit it.

    A format that carries its own zone (`%z`) must not also be shifted by `minutes_ahead_of_utc`.
    That would move the time twice, so the rule is rejected and the file stays in doubt.
    """
    try:
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", str(value)):
            return value
        form = rule["format"]
        minutes = float(rule.get("minutes_ahead_of_utc") or 0)
        if form in ("epoch_ms", "epoch_s"):
            moment = datetime.fromtimestamp(float(value) / (1000 if form == "epoch_ms" else 1), timezone.utc)
        else:
            moment = datetime.strptime(value, form)
            if moment.tzinfo is not None:
                if minutes:
                    return value  # the zone is already in the text; a second shift is a contradiction
                moment = moment.astimezone(timezone.utc)
        return (moment - timedelta(minutes=minutes)).strftime(UTC)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return value


class Model:
    """One model of the free service. Replies are kept in a file and used again for the same prompt."""
    turn, last = threading.Lock(), 0.0

    def __init__(self, name, saved, live=True):
        self.name, self.saved, self.live, self.lock = name, Path(saved), live, threading.Lock()
        self.replies, self.silent = {}, 0
        if self.saved.exists():
            for line in self.saved.read_text("utf-8").splitlines():
                reply = json.loads(line)
                self.replies[reply["model"], reply["key"]] = reply

    def ask(self, prompt, key):
        """`key` names the file. The prompt itself can be rebuilt, so only the reply is saved."""
        if (self.name, key) in self.replies:
            return self.replies[self.name, key]
        if not self.live:
            raise KeyError(f"no saved reply from {self.name} for {key}")
        body = {"model": self.name, "messages": [{"role": "user", "content": prompt}], "max_tokens": 8192, "temperature": 0, "seed": 0}
        if "kimi" in self.name:
            body["reasoning_effort"] = "low"
        reply = {"model": self.name, "key": key, "text": None, "tokens_in": 0, "tokens_out": 0, "seconds": None, "tries": 0, "error": None}
        if self.silent >= 3:  # the service has stopped answering for this model, so stop asking
            return {**reply, "error": "gave up after 3 files without an answer"}
        for reply["tries"] in range(1, 3):
            with Model.turn:
                time.sleep(max(0, Model.last + GAP - time.monotonic()))
                Model.last = time.monotonic()
            began = time.perf_counter()
            request = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": f"Bearer {os.environ['NVIDIA_API_KEY']}"})
            try:
                with urllib.request.urlopen(request, timeout=90) as response:
                    result = json.load(response)
                reply.update(text=result["choices"][0]["message"].get("content"), seconds=round(time.perf_counter() - began, 2), error=None,
                             tokens_in=result["usage"]["prompt_tokens"], tokens_out=result["usage"]["completion_tokens"])
                break
            except urllib.error.HTTPError as error:
                reply["error"] = f"HTTP {error.code}"
                if error.code not in (408, 429, 500, 502, 503, 504):
                    break
                time.sleep(5 * reply["tries"])
            except (OSError, ValueError, KeyError) as error:
                reply["error"] = type(error).__name__
        with self.lock:
            self.silent = 0 if reply["text"] else self.silent + 1
            if not reply["text"]:
                return reply  # not saved, so a later run asks again
            self.replies[self.name, key] = reply
            with open(self.saved, "a", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(reply, ensure_ascii=False) + "\n")
        return reply

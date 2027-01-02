"""Strict, domain-neutral completeness check for normalized CSV input.
No partial report: malformed, missing, unknown or conflicting entries block publication.
The legacy delivery ingestion/persistence pipeline remains separate.
"""
import argparse
import hashlib
import re
from pathlib import Path
import json

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
VALUE = re.compile(r"(?:0|[1-9][0-9]{0,8})\Z")
LIMIT = 50_000 # bound interactive workload
CONTRACT = "wbo-gate-v1"
ISSUES = ("invalid_expected", "duplicate_expected", "invalid_row", "unknown_id", "conflicting_duplicate", "missing", "empty_expected")

def check(expected, rows, kind):
    return _check(expected, rows, kind, len(expected), len(rows))

def _check(expected, rows, kind, expected_count, received_count):
    if kind not in ("rate", "sum"):
        raise ValueError("Choose rate or sum")
    if expected_count > LIMIT or received_count > LIMIT:
        raise ValueError(f"At most {LIMIT:,} rows per file")
    counts = dict.fromkeys(ISSUES, 0)
    evidence = []
    def issue(code, ident, line):
        counts[code] += 1
        if len(evidence)<50:
            evidence.append({"kind":code,"id":ident,"line":line})
    wanted, seen = {}, {}
    for n, ident in enumerate(expected,2):
        if not isinstance(ident,str) or not ID.fullmatch(ident):
            issue("invalid_expected", str(ident), n)
        elif ident in wanted:
            issue("duplicate_expected", ident, n)
        else:
            wanted[ident]=n
    if not wanted:
        issue("empty_expected","",0)
    duplicate=plain_sum=plain_count=0
    for n, row in enumerate(rows,2):
        ident = row[0] if row else ""
        value = row[1] if len(row)==2 else ""
        # A matching expected ID has already passed ID validation.
        known = isinstance(ident, str) and ident in wanted
        valid_id = known or (isinstance(ident, str) and ID.fullmatch(ident))
        valid_value = isinstance(value, str) and (value in ("0", "1") if kind == "rate" else VALUE.fullmatch(value))
        if not valid_id or not valid_value:
            issue("invalid_row",str(ident),n)
            continue
        number=int(value)
        plain_sum+=number
        plain_count+=1
        if not known:
            issue("unknown_id",ident,n)
        elif ident in seen:
            if seen[ident]==number:
                duplicate+=1
            else:
                issue("conflicting_duplicate",ident,n)
        else:
            seen[ident]=number
    for ident,line in wanted.items():
        if ident not in seen:
            issue("missing",ident,line)
    blocked=any(counts.values())
    return {"expected":len(wanted),"received":received_count,"matched":len(seen),"duplicates":duplicate,
            "counts":counts,"evidence":evidence,"plain_sum":plain_sum,"plain_count":plain_count,
            "checked_sum":None if blocked else sum(seen.values()),"checked_count":None if blocked else len(seen)}

def _lines(text, header):
    """Intentionally restricted CSV dialect: ASCII IDs, nonnegative integers, no quoting.
    Reject extra columns and malformed headers; accept UTF-8 BOM, CRLF and final newline."""
    if len(text.encode("utf-8"))>2_000_000:
        raise ValueError("File exceeds 2 MB")
    text = text.removeprefix("\ufeff").replace("\r\n","\n")
    # Check the row bound before allocating a list per line. A 2 MB file
    # made of newlines otherwise creates millions of short-lived objects.
    if text.count("\n") - int(text.endswith("\n")) > LIMIT:
        raise ValueError(f"At most {LIMIT:,} rows per file")
    lines=text.split("\n")
    if lines[-1]=="":
        lines.pop()
    if not lines or lines[0]!=header:
        raise ValueError(f"Required header: {header}")
    return lines[1:]

def parse(text, header):
    lines = _lines(text, header)
    return lines if header == "id" else [line.split(",") for line in lines]

def run(expected, received, kind):
    ids = _lines(expected, "id")
    lines = _lines(received, "id,value")
    # Consume one received row at a time rather than building a nested row list.
    return _check(ids, (line.split(",") for line in lines), kind, len(ids), len(lines))

def receipt(expected, received, kind):
    """Reproducible decision for the exact submitted UTF-8 texts.
    This binds the inputs to the result; it is not a signature or proof of truth."""
    result = run(expected, received, kind)
    return {
        "contract": CONTRACT,
        "metric": kind,
        "decision": "blocked" if result["checked_sum"] is None else "complete",
        "sha256": {
            "expected": hashlib.sha256(expected.encode("utf-8")).hexdigest(),
            "received": hashlib.sha256(received.encode("utf-8")).hexdigest(),
        },
        "result": result,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check two normalized UTF-8 CSV files.")
    parser.add_argument("expected", type=Path)
    parser.add_argument("received", type=Path)
    parser.add_argument("metric", choices=("rate", "sum"))
    parser.add_argument("--receipt", action="store_true", help="Include input SHA-256 hashes and the decision.")
    parser.add_argument("--require-complete", action="store_true",
                        help="Exit 3 on a blocked decision, while still printing evidence.")
    args = parser.parse_args()
    try:
        # Bound file reads before decoding; do not allocate arbitrary-size input.
        texts = []
        for path in (args.expected, args.received):
            with path.open("rb") as source:
                data = source.read(2_000_001)
            if len(data) > 2_000_000:
                raise ValueError("File exceeds 2 MB")
            texts.append(data.decode("utf-8"))
        output = (receipt if args.receipt else run)(*texts, args.metric)
    except (OSError, UnicodeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(output, indent=2))
    result = output['result'] if args.receipt else output
    if args.require_complete and result['checked_sum'] is None:
        raise SystemExit(3)

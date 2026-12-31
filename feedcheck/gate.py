"""Strict, domain-neutral completeness check for normalized CSV input.
No partial report: malformed, missing, unknown or conflicting entries block publication.
The legacy delivery ingestion/persistence pipeline remains separate.
"""
import re
from pathlib import Path
import json
import sys

ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
VALUE = re.compile(r"(?:0|[1-9][0-9]{0,8})\Z")
LIMIT = 50_000 # bound interactive workload
ISSUES = ("invalid_expected", "duplicate_expected", "invalid_row", "unknown_id", "conflicting_duplicate", "missing", "empty_expected")

def check(expected, rows, kind):
    if kind not in ("rate", "sum"):
        raise ValueError("Choose rate or sum")
    if len(expected)>LIMIT or len(rows)>LIMIT:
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
        if not isinstance(ident,str) or not ID.fullmatch(ident) or not isinstance(value,str) or not VALUE.fullmatch(value) or (kind=="rate" and value not in ("0","1")):
            issue("invalid_row",str(ident),n)
            continue
        number=int(value)
        plain_sum+=number
        plain_count+=1
        if ident not in wanted:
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
    return {"expected":len(wanted),"received":len(rows),"matched":len(seen),"duplicates":duplicate,
            "counts":counts,"evidence":evidence,"plain_sum":plain_sum,"plain_count":plain_count,
            "checked_sum":None if blocked else sum(seen.values()),"checked_count":None if blocked else len(seen)}

def parse(text, header):
    """Intentionally restricted CSV dialect: ASCII IDs, nonnegative integers, no quoting.
    Reject extra columns and malformed headers; accept UTF-8 BOM, CRLF and final newline."""
    if len(text.encode("utf-8"))>2_000_000:
        raise ValueError("File exceeds 2 MB")
    lines=text.removeprefix("\ufeff").replace("\r\n","\n").split("\n")
    if lines[-1]=="":
        lines.pop()
    if not lines or lines[0]!=header:
        raise ValueError(f"Required header: {header}")
    rows=[line.split(",") for line in lines[1:]]
    if header=="id":
        return [row[0] if len(row)==1 else ",".join(row) for row in rows]
    return rows

def run(expected, received, kind):
    return check(parse(expected,"id"),parse(received,"id,value"),kind)

if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("Usage: python -m feedcheck.gate expected.csv reported.csv rate|sum")
    print(json.dumps(run(Path(sys.argv[1]).read_bytes().decode("utf-8"),Path(sys.argv[2]).read_bytes().decode("utf-8"),sys.argv[3]),indent=2))

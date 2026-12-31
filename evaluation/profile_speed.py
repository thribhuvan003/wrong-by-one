"""Paired end-to-end comparison of original vs bounded timestamp cache.
Run: python -m evaluation.profile_speed 100000 3 evidence/timestamp-cache.json
The old parser is retained verbatim for this experiment; same import, report and inputs."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import gc, json, platform, random, sqlite3, statistics, sys, time
from evaluation.benchmark import generate, checked
from feedcheck import importer

def original(text):
    if not isinstance(text, str) or not importer.MOMENT.fullmatch(text):
        raise importer.RowError(f"not a whole second with a time zone: {text!r}")
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError) as error:
        raise importer.RowError(f"not a real date and time: {text!r}") from error

def main():
    n, trials, output = int(sys.argv[1]),int(sys.argv[2]),Path(sys.argv[3])
    data=generate(random.Random(91),n,1000)
    current=importer.parse_utc
    result={"rows":n,"trials":trials,"seed":91,"page_size":1000,"python":platform.python_version(),"platform":platform.platform(),"sqlite":sqlite3.sqlite_version,
            "scope":"Fixture generation excluded; full import + report, new SQLite DB each run, same generated file; cache cleared before each run. Minute-resolution timestamps repeat. Not a cross-machine comparison.",
            "before":[],"after":[]}
    try:
        for i in range(trials):
            for name,method in ([("before",original),("after",current)] if i%2==0 else [("after",current),("before",original)]):
                importer.parse_utc=method
                importer._parse_utc_text.cache_clear()
                gc.collect()
                with TemporaryDirectory() as folder:
                    start=time.perf_counter(); answer=checked(data[:3],Path(folder)/"run.db"); seconds=time.perf_counter()-start
                    if answer!=data[3]:raise AssertionError((answer,data[3]))
                    result[name].append({"seconds":seconds,"db_bytes":(Path(folder)/"run.db").stat().st_size})
                    print(n,i,name,round(seconds,3),answer,flush=True)
    finally: importer.parse_utc=current; importer._parse_utc_text.cache_clear()
    result["truth"]=list(data[3])
    result["median_seconds"]={k:statistics.median(x["seconds"] for x in result[k]) for k in ("before","after")}
    output.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
if __name__=="__main__":main()

"""Experimental native boundary check; no production integration.
Run cargo test --manifest-path rust-utc/Cargo.toml then cargo build --release --manifest-path rust-utc/Cargo.toml.
Run python -m evaluation.rust_utc_probe PATH_TO_DLL_OR_SO [rows].
Includes buffer encoding/output conversion. Does not time SQLite or compare the full importer.
"""
import ctypes, random, statistics, sys, time
from datetime import datetime, timedelta, timezone

def main():
    lib=ctypes.CDLL(sys.argv[1])
    batch=lib.canonical_utc_batch
    batch.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_int64)]
    batch.restype=ctypes.c_int32
    n=int(sys.argv[2]) if len(sys.argv)>2 else 100_000
    rng=random.Random(32)
    base=datetime(1970,1,1,tzinfo=timezone.utc)
    rows=[(base+timedelta(seconds=rng.randrange(-1_000_000_000,2_000_000_000))).strftime("%Y-%m-%dT%H:%M:%SZ") for _ in range(n)]
    def py(values):
        return [int(datetime.fromisoformat(v).timestamp()) for v in values]
    def rust(values):
        buf="".join(values).encode("ascii")
        # Only fixed-length canonical strings enter this probe; general formats fall back to Python.
        if len(buf)!=20*len(values):raise ValueError("noncanonical length")
        out=(ctypes.c_int64*len(values))()
        if batch(buf,len(values),out)!=0:raise RuntimeError("native batch failed")
        return list(out)
    expected=py(rows)
    assert rust(rows)==expected
    invalid=["1900-02-29T00:00:00Z","2026-01-01T24:00:00Z","2026-01-01T00:00:60Z"]
    assert rust(invalid)==[-2**63]*len(invalid)
    times={"python":[],"rust":[]}
    for i in range(5):
        for name,fn in ([("python",py),("rust",rust)] if i%2==0 else [("rust",rust),("python",py)]):
            start=time.perf_counter();result=fn(rows);times[name].append(time.perf_counter()-start)
            assert result==expected
    print({"rows":n,"seconds":times,"medians":{k:statistics.median(v) for k,v in times.items()}})
if __name__=="__main__":main()

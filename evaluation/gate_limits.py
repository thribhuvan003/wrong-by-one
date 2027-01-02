"""Compare parser bounds against a prior gate.py without rewriting evidence.

Example:
  git show 4da823a:feedcheck/gate.py > /tmp/old-gate.py
  python -m evaluation.gate_limits /tmp/old-gate.py
"""
import argparse
import gc
import importlib.util
import json
import platform
from pathlib import Path
from statistics import median
import time
import tracemalloc

from feedcheck import gate

N = 50_000
BAD_N = 200_000


def load_baseline(path):
    spec = importlib.util.spec_from_file_location("old_gate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--baseline-ref", default="4da823a13ce38b07ddfff66c1531bd33cba02a97")
    parser.add_argument("--include-sum", action="store_true")
    parser.add_argument("--runs", type=int, default=5, choices=range(3, 16))
    args = parser.parse_args()
    baseline = load_baseline(args.baseline)
    ids = [f"R{i:05}" for i in range(N)]
    expected = "id\n" + "\n".join(ids)
    observed = "id,value\n" + "\n".join(f"{i},1" for i in ids)
    excessive = "id\n" + "x\n" * BAD_N
    workloads = {"valid_50k": (expected, observed, "rate"), "reject_200k": (excessive, "id,value\nx,1", "rate")}
    if args.include_sum:
        summed = "id,value\n" + "\n".join(f"{ident},{i*17}" for i, ident in enumerate(ids))
        workloads["valid_sum_50k"] = (expected, summed, "sum")
    results = {}

    for name, (a, b, kind) in workloads.items():
        def run(module):
            try:
                return module.run(a, b, kind)
            except ValueError as exc:
                return str(exc)
        reference = run(baseline)
        assert reference == run(gate)
        if name.startswith("valid_"):
            assert reference["checked_count"] == N
        else:
            assert reference == "At most 50,000 rows per file"
        trials = {label: {"seconds": [], "peak_mib": []} for label in ("before", "after")}
        versions = (("before", baseline), ("after", gate))
        for i in range(args.runs):
            for label, module in (versions if i % 2 == 0 else versions[::-1]):
                gc.collect()
                start = time.perf_counter()
                value = run(module)
                trials[label]["seconds"].append(round(time.perf_counter() - start, 6))
                assert value == reference
                del value
                gc.collect()
                tracemalloc.start()
                try:
                    value = run(module)
                    _, peak = tracemalloc.get_traced_memory()
                finally:
                    tracemalloc.stop()
                assert value == reference
                trials[label]["peak_mib"].append(round(peak / 1024**2, 4))
                del value
        for row in trials.values():
            row["median_seconds"] = median(row["seconds"])
            row["median_peak_mib"] = median(row["peak_mib"])
        results[name] = {"expected_bytes": len(a.encode()), "received_bytes": len(b.encode()), **trials}
    print(json.dumps({"baseline": args.baseline_ref,
                      "environment": {"python": platform.python_version(), "os": platform.system()},
                      "scope": f"{args.runs} paired alternating runs, inputs prebuilt; traced Python allocations only, not process RSS; untraced wall time, single Linux workspace. Both versions returned identical values or rejection.",
                      "results": results}, indent=2))


if __name__ == "__main__":
    main()

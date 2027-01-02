# Wrong by One — explain the problem, show the proof

## In one sentence

A local data-quality gate that catches missing or contradictory records before they become misleading business reports.

## The five-second demonstration

The expected list has three parcels. One late parcel is missing from the received report, so the ordinary calculation says 50% instead of 33.3%. The checker cannot infer the missing value, so it blocks publication and names the missing ID. Restore the record: the reported and checked results now agree.

## The questions an interviewer will ask

| Question | Answer |
|---|---|
| What? | A completeness gate for rate and sum calculations that consumes two normalized CSV files. |
| Why? | Computing a percentage on only the arrived records can make an incomplete report look healthy. |
| Who? | Operations, finance, warehouse and analytics/engineering teams that reconcile exports. The site uses synthetic examples; it does not claim customers. |
| When and where? | Before publishing a report; in a local browser, a terminal, or a CI/data pipeline using the strict exit flag. |
| How? | Parse and bound the inputs, index expected IDs, validate received values, deduplicate identical repeats, detect discrepancies, and return a number only if the contract passes. |
| Why not SQL? | Strict SQL matches the gate's accuracy in the constructed cases. A SQL anti-join is often simpler when all data is already in a database. Our contribution is a small portable checker, reason/evidence output, and reproducible receipts. |
| Why Blood? | First optimized Python, then compared an opt-in native CLI with identical inputs/results. Blood v0.0.30 is pre-alpha and the build was verified on Linux x86-64 only. Python/JS remain stable defaults. |
| What can fail? | Without a trustworthy independent expected list, missing IDs in both files cannot be seen. Plausible wrong values can also pass. A SHA-256 fingerprint binds the inputs to a decision; it is not a signature or proof of truth. |

## Measured engineering evidence

- 1,600 constructed cases: 400 correct, 800 detectable faults withheld by both the gate and strict SQL, 400 silent-damage cases wrong for both. Not a production accuracy estimate.
- Optimized Python: 190.05 → 98.51 ms median for an in-memory 50k-row rate check; 17.73 → 13.21 MiB traced allocations; seven alternating pairs.
- Native CLI: Python 69.365 ms vs Blood 8.339 ms median, and 34,700 vs 10,212 KiB peak RSS; eleven alternating paired fresh Linux processes, 50k expected IDs, startup/file reads/validation/JSON included, no receipt hashing. All 1,840 tested complete decision JSON objects matched. Repeated CI confirmed the direction; absolute latency varies.
- Reproducible browser/Python SHA-256 receipts, resource caps and explicit refusal exit codes; automated differential, independent SQL, browser and native tests.

## Resume — pick the two strongest bullets

**Wrong by One — Data Reliability Gate | Python, SQLite, JavaScript, Blood, GitHub Actions**

- Built a fail-closed data validation gate for CSV-based rates and totals, withholding all 800 detectable damaged reports across 1,600 synthetic test cases while matching an independent strict SQL baseline.
- Developed and benchmarked an optional native CLI achieving 8.3× faster median execution and 71% lower peak process memory on 50K-ID synthetic workloads, with exact decision parity across 1,840 cases.
- Optional third bullet: Added reproducible SHA-256 decision receipts, bounded input processing and automated browser/contract CI checks, covering invalid files, duplicate/conflicting records and stale UI results.

Do not say 100% real-world accuracy, 8.3× faster browser, 71% lower allocation in the importer, or production adoption. Cite the particular workload and be prepared to explain why the two benchmarks measure different things. The project was developed with AI-assisted coding under the author's direction.

## A reusable way to present the next project

Start from the real user problem, then one concrete example. Let someone change an input and observe the real output, including a failure. Expose the architecture, test oracle, raw measurements, and trade-off for engineers without forcing the same detail on everyone. Benchmark against a credible baseline; show limitations as plainly as successes. Prefer a mechanical test that keeps evidence and presentation in sync over a permanent instruction telling future agents to remember a number.

Design inspiration: the public [Blood homepage](https://blood-lang.org/) uses concise claims, small runnable demonstrations, readable benchmark comparisons and accessible deeper technical proof. Wrong by One uses the principle, not Blood's assets, layout or visual identity.

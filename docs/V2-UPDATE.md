# Wrong by One v2 — strict, reusable gate

The new preview is a real browser-local checker. Four normalized scenarios share one contract. It accepts two CSVs; it does not send files to a server. The legacy Python + SQLite delivery pipeline remains intact, including historical range behavior and evidence, to avoid rewriting measured test history. The **new** gate returns an exact number or no number.

## Try it locally

Open `docs/v2/index.html`. GitHub Pages redirects the original entry points to v2; the historical delivery demo is preserved in `docs/legacy-index.html` and `docs/legacy-engineers.html`.

Python equivalent:
```
python -m feedcheck.gate expected.csv received.csv rate
python -m feedcheck.gate expected.csv received.csv sum
python -m unittest tests.test_gate tests.test_gate_site
python -m evaluation.gate_eval
python -m evaluation.profile_speed 100000 3 evidence/timestamp-cache.json
```

Expected CSV header: `id`; observed: `id,value`. Values are 0/1 for rates or nonnegative integers up to 999,999,999 for sums. Restricted CSV dialect; no quotes; max 50,000 rows / 2 MB per input. No live company data integration or arbitrary schema inference.

## Reproducible evidence

1,600 synthetic cases: 4 domains × 8 damage types × 50 seeds. One simple strict SQL baseline tied the gate. 400 clean/identical-repeat cases answered correctly, 800 detectable faults blocked, and all 400 silent-damage cases remained wrong. These tests exercise known requirements and do not estimate production accuracy.

The existing importer now uses a bounded valid-timestamp cache. 100k parcels: 3.299 s vs 2.439 s, median of three paired runs. 1M: 36.825 s vs 28.771 s, one paired run. Same answer and schema. The cache is cleared per trial. Workload uses repeated minute timestamps. Not a Windows benchmark, not a Rust speedup; no new performance claims for the browser gate.

## Rust experiment

Profiler identified timestamp validation and SQLite writes. The optional experiment in `rust-utc/` batch parses only fixed-width canonical UTC timestamps and returns epoch seconds, including transfer/conversion overhead in its microbenchmark. The toolchain was not available in the Linux workspace; these sources have **not been compiled or tested**. Run on the Windows laptop if Rust is installed:

```powershell
cargo test --manifest-path rust-utc/Cargo.toml
cargo build --release --manifest-path rust-utc/Cargo.toml
python -m evaluation.rust_utc_probe rust-utc/target/release/wbo_utc.dll 100000
```

Before integration: test timezone/fraction fallback, invalid dates, boundary parity and native buffer safety; then instrument a page batch in the existing importer and benchmark *full* import + report with 3–5 paired runs on repeated and high-cardinality time distributions. Keep Rust only if it wins meaningfully with all checks unchanged. Never compare this microbenchmark to end-to-end SQLite time.

## Decision log

- Main mental model: expected IDs vs observed data. Range output deferred from v2 public UX; historic legacy protocol/code kept for reproducibility.
- Four examples, not four external integrations. Browser and Python implementations are checked across the same 1,600 fixtures.
- Prefer a small bounded cache to a native dependency before measurement. Rust prototype is unverified.
- Dependent-on-source limitation: both files can omit an ID or contain a plausible wrong value. The gate cannot prove what happened.
- Public GitHub Pages entry points redirect to v2; historical evidence and the v1 delivery demo remain accessible.

# Wrong by One v2 — strict, reusable gate

The new preview is a real browser-local checker. Four normalized scenarios share one contract. It accepts two CSVs; it does not send files to a server. The legacy Python + SQLite delivery pipeline remains intact, including historical range behavior and evidence, to avoid rewriting measured test history. The **new** gate returns an exact number or no number.

## Try it locally

Open `docs/v2/index.html`. GitHub Pages redirects the original entry points to v2; the historical delivery demo is preserved in `docs/legacy-index.html` and `docs/legacy-engineers.html`.

Local browser preview: `python -m http.server 8000 --directory docs` (open http://localhost:8000/v2/). Python equivalent:
```
python -m feedcheck.gate expected.csv received.csv rate
python -m feedcheck.gate expected.csv received.csv sum
python -m feedcheck.gate expected.csv received.csv rate --receipt
python -m unittest -q tests.test_gate tests.test_gate_site tests.test_gate_evidence tests.test_gate_receipt
python -m evaluation.gate_eval
python -m evaluation.profile_speed 100000 3 evidence/timestamp-cache.json
```

Expected CSV header: `id`; observed: `id,value`. Values are 0/1 for rates or nonnegative integers up to 999,999,999 for sums. Restricted CSV dialect; no quotes; max 50,000 rows / 2 MB per input. No live company data integration or arbitrary schema inference.

## Receipt and input handling

A receipt stores the contract version, selected metric, complete/blocked decision, SHA-256 of the exact submitted UTF-8 texts and the gate result. The browser preserves uploaded raw text (including BOM and CRLF) until a user edits it, so uploading the same files and using the CLI produces identical receipt content. A receipt is reproducible, not a signature or source-truth guarantee. Malformed headers, invalid UTF-8 files and resource-limit violations are rejected without a receipt. Valid-format inputs with blocking data issues produce a blocked receipt. The default CLI output remains the prior result object; `--receipt` adds the receipt. CLI format/I/O errors return nonzero; scripts must inspect the decision before publication.

The UI invalidates a previous result immediately on upload, manual input or metric changes. Superseded async file reads cannot overwrite an edit; failed replacement uploads clear the old input. The parser checks excessive row counts before allocating per-row objects, and the CLI bounds file reads to 2 MB + 1 byte.

Browser development tests (not required to use the checker):
```
python -m pip install playwright==1.62.0
python -m playwright install chromium
python -m tests.browser_check
```
The GitHub Actions browser job also captures desktop/mobile/engineering screenshots as an artifact. Local Python/Node tests have no browser dependency.

## Reproducible evidence

1,600 synthetic cases: 4 domains × 8 damage types × 50 seeds. One simple strict SQL baseline tied the gate. 400 clean/identical-repeat cases answered correctly, 800 detectable faults blocked, and all 400 silent-damage cases remained wrong. These tests exercise known requirements and do not estimate production accuracy.

The existing importer now uses a bounded valid-timestamp cache. 100k parcels: 3.299 s vs 2.439 s, median of three paired runs. 1M: 36.825 s vs 28.771 s, one paired run. Same answer and schema. The cache is cleared per trial. Workload uses repeated minute timestamps. Not a Windows benchmark, not a Rust speedup; no new performance claims for the browser gate.

## Parser-limit benchmark

With inputs prebuilt, Python 3.12.16 Linux, five alternating paired runs against main commit `4da823a`: the 200,000-row stress file was rejected by both versions; median peak traced allocations were 19.91 MiB before and 0.38 MiB after (not process RSS). Median untraced time was 86.91 ms to 1.02 ms. Valid 50,000-row files produced identical results, 17.73 MiB peak each, with median time 144.56 ms to 163.38 ms. This is a cheaper rejection path, not a general speedup. See `evidence/gate-limits.json`; reproduce with `python -m evaluation.gate_limits /path/to/old-gate.py`.

Language decision: keep the simple Python/JavaScript implementations for this workload. Blood was considered but is early pre-alpha and no compiler was available in the workspace; no Blood performance or parity result is claimed. A migration needs a demonstrated end-to-end improvement, stable tooling and passing contract tests.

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

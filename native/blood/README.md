# Optional native gate (Blood)

This is a standalone executable for the same normalized CSV decision contract. It is **opt-in**, not a dependency of the browser or Python gate. Blood v0.0.30 is pre-alpha; this experiment is verified on Linux x86-64 only. It does not calculate receipt hashes or implement the historical SQLite importer. For reproducible receipts use Python or the browser.

## Build and use

On Linux x86-64 with Clang, download the [official v0.0.30 release](https://github.com/anomalyco/blood/releases/tag/v0.0.30). Verify before unpacking:

```sh
curl -fLsS -o blood.tar.gz https://github.com/anomalyco/blood/releases/download/v0.0.30/blood-0.0.30-linux-x86_64.tar.gz
echo '634709a5df3dcea0b6922ad6d48c426cfe92987f1457c4a13e678ab4915cf1ab  blood.tar.gz' | sha256sum -c -
mkdir -p /tmp/wbo-blood
tar -xzf blood.tar.gz -C /tmp/wbo-blood --no-same-owner
cd native/blood
/tmp/wbo-blood/blood check
/tmp/wbo-blood/blood test
/tmp/wbo-blood/blood build --release -o /tmp/wbo-gate
cd ../..
/tmp/wbo-gate expected.csv received.csv rate --require-complete
```

The inputs are restricted UTF-8 CSVs as described in the root README. Exit 0 is complete (or any valid-format decision without the strict flag); exit 3 is blocked with `--require-complete`; exit 2 rejects bad format, input or output. Output is the same decision JSON, not a receipt. The native reader bounds each regular file at 2 MB and rejects non-regular files.

## Reproduce the experiment

```sh
PYTHONPATH=. python native/blood/probe.py /tmp/wbo-gate
```

Requires Python 3.12 and GNU `time`. The probe first compares all 1,600 frozen cases and 240 generated CSV cases to the optimized Python gate, checks refusal and exit behavior, and only then times identical 50,000-ID synthetic inputs. Eleven alternating paired fresh processes per workload include startup, reads, parsing, decision and JSON; all timed results are checked for equality. Memory is peak RSS from `/usr/bin/time`.

| Workload | Python median | Blood median | Python peak RSS | Blood peak RSS |
|---|---:|---:|---:|---:|
| Valid rate | 69.365 ms | 8.339 ms | 34,700 KiB | 10,212 KiB |
| Valid sum | 78.795 ms | 8.815 ms | 36,812 KiB | 10,724 KiB |
| Missing rate | 68.291 ms | 8.291 ms | 34,708 KiB | 10,212 KiB |

[Raw samples](../../evidence/blood-gate.json) · [Verified experiment CI](https://github.com/thribhuvan003/wrong-by-one/actions/runs/53319811883) · [Compiler release](https://github.com/anomalyco/blood/releases/tag/v0.0.30).

This is a matched synthetic CLI benchmark, not production throughput or a browser/importer speed measurement. Results vary by machine and compiler. No security audit or Windows benchmark has been completed. The stable checker remains Python/JavaScript and the native job is restricted to relevant source changes or manual runs.

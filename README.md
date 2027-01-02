# Wrong by One

**Detect missing records before they become misleading reports.** A local completeness gate compares an independent list of expected IDs with received records, then calculates a rate or total — or refuses with specific row-level evidence.

[Try the live checker](https://thribhuvan003.github.io/wrong-by-one/) · [Engineering and evidence](https://thribhuvan003.github.io/wrong-by-one/v2/engineers.html) · [Implementation notes](docs/V2-UPDATE.md)

- An interactive missing-record example, plus four synthetic workflows: delivery, payments, inventory and telemetry.
- Paste or upload two normalized UTF-8 CSVs; your data stays in the browser. A JSON receipt binds the exact submitted inputs to the decision using SHA-256 hashes, complete issue counts and up to 50 individual examples.
- Across 1,600 constructed cases, the strict gate and strict SQL baseline tied: 400 correct, 800 detectable faults blocked, 400 undetectable errors. No production accuracy claim.
- Seven paired Linux runs against the original gate: 50k-row rate checks ran in 190.05 → 98.51 ms (48% lower median time) and 17.73 → 13.21 MiB of traced Python allocations; 200k-row rejects used 19.91 → 0.38 MiB (98% less). Same decisions. [Raw measurements](evidence/gate-optimized.json).
- Optional Blood native CLI: **8.3× faster and 71% lower peak process memory** on a 50k-row rate case than the optimized Python CLI; 1,840 exact JSON parity cases. [Method and evidence](native/blood/README.md). Linux experiment only; does not generate receipts.
- Stable gate has zero runtime dependencies: Python standard library or plain JavaScript. Inputs are capped at 50,000 rows and 2 MB each, with row-count rejection before row allocation.

## Presenting the project

- **What and why:** a missing record can silently skew a rate or sum. The checker reconciles a separate expected ID list with the reported records before publishing the number.
- **Who and when:** operations, finance and engineering teams before publishing an aggregate from a normalized export. It is a standalone demo for those workflows, not a deployed customer integration.
- **How:** deterministic validation and reconciliation, explicit refusal, and reproducible evidence. An independent source is required; consistency is not proof of truth.
- **Proof:** the public demo exposes the exact CSV inputs and actual decision JSON. The [engineering page](https://thribhuvan003.github.io/wrong-by-one/v2/engineers.html) contains test design, matched benchmarks and limitations.

[Interview walkthrough, resume bullets, and trade-offs](docs/PRESENTATION.md)

## Try the same check in a browser or terminal

Open the live checker, or serve `docs/` locally with `python -m http.server 8000 --directory docs`. The browser can export a reproducible receipt; the CLI can generate the equivalent JSON from the same UTF-8 inputs.

```sh
python -m feedcheck.gate expected.csv received.csv rate --receipt --require-complete
python -m unittest -q tests.test_gate tests.test_gate_site tests.test_gate_evidence tests.test_gate_receipt
```

With `--require-complete`, exit 3 means the report is blocked; the receipt is still printed. Exit 2 means input was rejected. Use this flag before publication in CI or shell scripts. The rate metric accepts 0/1; the sum metric accepts nonnegative integers. The result is exact relative to the submitted inputs, or blocked. A passing check does not prove source truth; an omission from both files or a plausible wrong value remains undetectable. A receipt binds input fingerprints and result, but is not digitally signed and may contain IDs.

CI runs Python/JavaScript contract checks (including 1,600 fixed cases and 240 generated CSVs), independent SQL evidence recomputation, and real desktop/mobile browser acceptance tests. Browser tests require Playwright only for development (see implementation notes). The legacy Python + SQLite delivery importer, range-based demo, historical benchmarks and experimental uncompiled Rust parser are preserved below.

## Historical delivery-specific implementation (v1)

**A tool that warns you when a delivery company's score looks better than it really is, because some parcel records are missing.**

You order shoes and the app says "arriving by Tuesday". If they come on Tuesday, that is on time. If they come on Wednesday, that is
late. Shops score their delivery company this way: 90 of 100 parcels on time is 90%.

Now say the record of one late parcel gets lost. The score goes up, and nobody notices. It is like working out a class average
without seeing that a failed student's paper is missing. This project notices the missing paper. It then gives the exact score, the
lowest and highest the score could be, or no score at all, with the reason.

![The page: parcel L04 is missing, the ordinary report says 50%, the checked report gives no number](docs/images/page.png)

## The problem

The delivery company sends a file every day, and a report turns it into a percentage. In the picture, 1 of 3 parcels was on time,
which is 33%. When the late parcel L04 is missing from the file, the ordinary report says 1 of 2, or 50%, and nobody is told.

Most reports then do one of two things. They count whatever arrived, which can be wrong. Or they stop at the first problem, which
is safe, but leaves people with nothing even when 2 parcels out of 400 are missing.

## Who can use it

- **People who pay or judge a delivery company** and need to know if today's percentage can be trusted.
- **Data and analytics engineers** whose dashboards are built on files that someone else sends.
- **Anyone with a count and a list to check it against**, such as orders and payments, or patients and test results. The parcel
  code would need changing, but the method is the same.

It is a working demo with made-up parcels, not a finished product. No company uses it.

## What already exists

These tools are good and far bigger than this project. They answer "is the data good enough?" This project adds one more
question: "then how wrong can the number be?"

| Tool | What it does when a few rows are missing or bad |
|---|---|
| [dbt tests](https://docs.getdbt.com/reference/resource-configs/severity) | Warn or fail, and [skip what is built on top](https://docs.getdbt.com/reference/commands/build) |
| [Great Expectations](https://github.com/fivetran/great_expectations), [Soda](https://docs.soda.io/reference/contract-language-reference) | Pass or fail against a limit you choose, such as "99% of rows are fine" |
| [AWS Glue Data Quality](https://docs.aws.amazon.com/glue/latest/dg/dqdl-rule-types-DatasetMatch.html) | Compares with a second data set and gives the share of rows that match |
| **Wrong by One** | Says how low and how high the on-time number can be, and names the parcels in doubt |

Published prices checked 31 December 2026: dbt's hosted Developer plan is free for one seat and Starter is $100/user/month (dbt Core itself is open source);
Great Expectations' GX Core is free and its hosted GX Cloud was made unavailable to the public in June 2026; Soda sells hosted plans by quote;
AWS Glue Data Quality is $0.44 per DPU-hour. Wrong by One is free: Python's standard library and SQLite, with no account, API or per-row cost.

I read their documentation and did not find one that turns doubtful rows into a range on the final number. I may have missed one.
The mathematics is not new: economists have used worst-case ranges for missing answers since
[Charles Manski's work](https://cran.r-project.org/web/packages/attrition/readme/README.html) in 1990, and
[database researchers](https://arxiv.org/abs/2004.04139) have used them for missing rows.

## What is different here

- **A range you can act on.** With 2 of 400 parcels missing, it says "71.0% to 71.5%": the lowest if both were late, the highest if
  both were on time. Above 1% in doubt it gives no number and says why.
- **A second source.** The file is compared with the company's own parcel list, because nothing inside a file shows what is missing
  from it.
- **A warning when that is enough.** A new field or hub name does not touch the number, so the file passes and the report names what
  is new. A missing or renamed field still stops it.
- **A person approves repairs.** When a field is renamed, a fixed rule drafts a repair and quotes the company's notice. A person
  approves it by name. If the notice changes later, the approval stops counting.
- **Proof with every number.** You can open the exact parcels, rows and SQL behind it.

## What I measured

All data is made up. AI agents that had not seen the program wrote the damage, in four sets. After each set I fixed what it showed,
then got a new one. The first results of every set are kept in [`evidence/`](evidence).

A true answer is the right number, or a range at most 2 points wide that holds it. This is the newest set, run once with the code
frozen. 85 files had damage that breaks a rule or leaves another trace. For this test the 1% limit was raised to 5% for the program and the
SQL checks, so the 2 points decided:

| 85 new damaged files | Ordinary report | Strict SQL, with ranges | **Wrong by One** | + AI helper | + more formats |
|---|---|---|---|---|---|
| True answer | 24 | 33 | **33** | 44 | 48 |
| No number | 15 | 42 | **42** | 30 | 27 |
| Wrong number | 46 | 10 | **10** | 11 | 10 |

- **Strict SQL did exactly as well.** My first comparison did not let the SQL checks give a range, and a reviewer called that unfair.
  With ranges allowed they matched this program on all 120 files.
- **Some damage breaks no rule.** In 35 more files every report was wrong on all 35.
- The last two columns are experiments, not today's program.

**Development re-score (not held-out).** The table above is still the first frozen run. After it I made the program read times that
name their zone, and fixed the AI repair validator so a format with its own zone cannot also be shifted by a rule. Re-scoring the same
120 files and saved replies ([`evidence/ai-dev.json`](evidence/ai-dev.json)) with today's code gives, on the same 85 files:

| Re-scored with today's code (true / no number / wrong) | Strict SQL, with ranges | **Wrong by One** | + AI helper | + 37-line reader |
|---|---|---|---|---|
| 85 damaged files | 33 / 42 / 10 | 43 / 32 / 10 | 48 / 27 / 10 | 48 / 27 / 10 |

The set is no longer held out, so the frozen table stays the benchmark number. In this re-score the AI helper adds 5 true answers
and no new wrong answer, but matches the deterministic reader and costs about 25 seconds and 4,600 tokens per call.

First results of the older sets, where the SQL checks could only give an exact number or nothing:

| First results | Ordinary report | Strict SQL checks | **Wrong by One** |
|---|---|---|---|
| Set one, 2,600 files: true / none / wrong | 1,130 / 600 / 870 | 517 / 1,885 / 198 | 1,059 / 1,336 / 205 |
| Set two, 1,400 files | 837 / 300 / 263 | 564 / 836 / 0 | 746 / 654 / 0 |
| Set three, 1,600 files | 699 / 100 / 801 | 495 / 918 / 187 | 796 / 604 / 200 |

Most true answers of this program are ranges. The ordinary report gives more exact numbers, and many more wrong ones.

| Other tests | Result |
|---|---|
| One million parcels | Wrong by One took 53 seconds. Strict SQL checks: 28. Ordinary report: 28. Extra memory was 123 MB, and it wrote 342 MB of disk; the ordinary report worked in memory |
| Program killed 400 times | 255 kills landed before the import finished and 222 left the database file half changed. All 400 recovered, and the earlier file was untouched. The power was not cut |
| Small mistakes put into the code, one at a time | The tests noticed 191 of 215. The missed ones are listed in `evidence/mutants.json` |

## Would AI do better?

**Alone, yes.** Claude Opus 5.6, with Python, judged one file for each of the 24 new kinds of damage. It gave 9 true answers and 2 wrong
ones. This program gave 5 and 9. On 40 older files it was 30 and 1 against 25 and 2. It noticed odd patterns that the program does
not look for, such as 25 parcels delivered on the exact second they were promised. It used 119,899 tokens for the 24 files.

**As a helper, no.** Nemotron 3.5 Super, on NVIDIA's free service, saw a short summary of each file the program refused and could
fill in a small repair form. The program then checked the repaired file. 11 repairs were right. One passed every check and was wrong,
because the AI's form gave the time zone twice and my code subtracted both. I then fixed the validator so that contradictory form is
rejected and gives no number, and added a test for it. [37 lines of ordinary code](evaluation/tolerant.py) repaired 15 files and broke none in
that set. So the AI helper stayed an [experiment](evaluation/ai_repair.py), and the program learned to read any time that names its zone.

Kimi K3.1 Pro, MiniMax M3.1 Flash and Nemotron Bolt never answered on the free service, so this does not compare models.

## Where it is weak

- A new field passes with a warning, but the program cannot know what it means. If it changes what the old fields mean, such as
  a new "cancelled" column, the number can be wrong. The reader has to act on the warning.
- After a hub is renamed, the total is right, but the split by hub shows the old and new names as different hubs.
- Some damage breaks no rule, such as a believable wrong time. The program gives a wrong number then.
- It has no check for odd patterns, such as many parcels delivered on the exact second they were promised. Claude noticed those.
- It is slower than the ordinary report and uses more disk.
- It was not better than strict SQL checks at avoiding wrong numbers. SQL checks that may give a range did as well.
- An undelivered parcel is put in doubt. A real on-time score would probably call it late.

## How it works

![The delivery file and the parcel list go through four steps in one SQLite transaction and come out as an exact number, a range or no number](docs/architecture.svg)

The code is about 900 lines of Python in [`feedcheck/`](feedcheck) and one web page. Start with
[`importer.py`](feedcheck/importer.py), which reads and checks a file, then [`report.py`](feedcheck/report.py), which gives the answer.

## Try it

You need Python 3.13. There is nothing to install.

```powershell
python -m feedcheck
```

Open http://127.0.0.1:8321 and click a parcel to lose it. This page talks to the real program.

There is also a small website at [thribhuvan003.github.io/wrong-by-one](https://thribhuvan003.github.io/wrong-by-one/), also in [`docs/`](docs): a [short introduction](docs/index.html) and a [page for engineers](docs/engineers.html).
It cannot run Python, so it shows answers that `python -m evaluation.record_site` saved from the real program. A test fails if they
no longer match.

## Check it yourself

```powershell
python -m unittest                                 # 115 tests, under a minute
python -m evaluation.ai_test score fresh           # the newest set again, from the saved AI replies, no key needed
python -m evaluation.benchmark accuracy            # all four sets with today's code, a few minutes
python -m evaluation.benchmark speed               # 10,000 to 1,000,000 parcels, about 10 minutes, Windows only
python -m evaluation.crash_test                    # 400 kills, about 3 minutes
python -m evaluation.mutate                        # puts small mistakes into the code; the tests should notice
```

`python -m evaluation.ai_test run fresh` asks the model again. It reads the key from `NVIDIA_API_KEY` and never stores it. Times are the
middle of five runs on an Intel i5-12450H laptop with 8 GB of memory, Windows 11. I published the code and its results together, so git
cannot prove which results came first. Little memory was free during the speed test, so checking one million parcels
took between 45 and 104 seconds.

## Credit

Only Python's standard library, SQLite and plain HTML, CSS and JavaScript. Checking data before publishing it is a known pattern
called [write, audit, publish](https://lakefs.io/blog/data-engineering-patterns-write-audit-publish/). The architecture picture was
drawn with [Rough.js](https://roughjs.com) and the Excalifont typeface. An AI coding assistant wrote most of the code and tests
under my direction.

[Decisions and mistakes](docs/decisions.md)

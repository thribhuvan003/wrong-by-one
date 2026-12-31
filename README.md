# Wrong by One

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

## What got better, measured

AI agents that never saw the code wrote the damage and the strict SQL checks to compare with. Both rounds show first results,
before anything was changed because of them. They count only the kinds of damage that leave a trace a check could find.

| Round one: 26 kinds of damage, 2,600 files | Ordinary report | Strict SQL checks | **Wrong by One** |
|---|---|---|---|
| True answer: the right number, or a range that holds it | 1,130 (43%) | 517 (20%) | **1,059 (41%)** |
| No number | 600 (23%) | 1,885 (72%) | **1,336 (51%)** |
| Wrong number | 870 (33%) | 198 (8%) | **205 (8%)** |

Round one showed two faults in my program, and I fixed both: a date of 1970 was believed, and one field sent twice in one row
stopped the whole file. Because it had now learned from those files, a new author wrote a second set.

| Round two: 14 new kinds of damage, 1,400 files | Ordinary report | Strict SQL checks | **Wrong by One** |
|---|---|---|---|
| True answer | 837 (60%) | 564 (40%) | **746 (53%)** |
| No number | 300 (21%) | 836 (60%) | **654 (47%)** |
| Wrong number | 263 (19%) | 0 | **0** |

After both rounds I changed one rule: a new field or a new hub name no longer stops the file. It passes with a warning. Today's
code on the same files, which it has now seen, so this is not a fair test:

| Today's code, files already seen | Round one | Round two |
|---|---|---|
| True answer | 1,357 (52%) | 946 (68%) |
| No number | 1,050 (40%) | 454 (32%) |
| Wrong number | 193 (7%) | 0 |

On the first results, the ordinary report answers more often but is wrong in up to a third of the damaged files. Wrong by One makes about as few
mistakes as strict checks and gives a true answer more often: twice as often in round one, a third more in round two. Half of its
ranges were at most 0.3 points wide.

| Other tests | Result |
|---|---|
| One million parcels | Checked in about 25 seconds with 123 MB of extra memory. Strict SQL checks: 17 seconds, 72 MB |
| Memory compared with my first version, same million parcels | 123 MB instead of 781 MB, about 6 times less |
| Import killed at 1,000 random moments | 1,000 recovered with the right number. 699 kills landed while it was still reading |
| Safety checks removed one at a time | The tests noticed all 44 |

## Would an LLM do better?

On accuracy, yes, in this small test. I gave Claude Opus 5.6 one file for each of the 40 kinds of damage, with the parcel list and Python to use.
It was told that a file might be damaged, but not how.

| The same 40 files | Ordinary report | Strict SQL checks | Wrong by One | LLM |
|---|---|---|---|---|
| True answer | 19 | 11 | 25 | 30 |
| No number | 9 | 27 | 13 | 9 |
| Wrong number | 12 | 2 | 2 | 1 |

The LLM worked out changes nobody had planned for, such as a renamed field or times in a new format. My program had already seen these
files and the LLM had not, so the gap may be bigger than it looks. Its one wrong answer is open to argument: it left out a parcel the
company had called unusable, as the task told it to.

What still speaks for plain code: it gives the same answer every time, it checks a million rows, it costs nothing to run, and nobody has to
trust a guess that a renamed field means the same. One try on 40 small files does not show how steady the LLM is. For files the program refuses, an LLM that
drafts a repair for a person to approve looks worth building. It is not built. The answers are in
[`llm-run.json`](evidence/llm-run.json).

## Where it is weak

- A new field passes with a warning, but the program cannot know what it means. If it changes what the old fields mean, such as
  a new "cancelled" column, the number can be wrong. The reader has to act on the warning.
- After a hub is renamed, the total is right, but the split by hub shows the old and new names as different hubs.
- Some damage leaves no trace, such as a believable wrong time. All three reports were wrong on 314 of those 400 files in round one
  and on 526 of 600 in round two. No check on this data can fix that.
- It is slower than both others: about 25 seconds for one million parcels, against 17 for the strict SQL checks and 12 for the ordinary report.
- It was not better than strict checks at avoiding wrong numbers. The gain is fewer empty reports.

## How it works

![Architecture](docs/architecture.png)

The code is about 880 lines of Python in [`feedcheck/`](feedcheck) and one web page. Start with
[`importer.py`](feedcheck/importer.py), which reads and checks a file, then [`report.py`](feedcheck/report.py), which gives the answer.

## Try it

You need Python 3.13. There is nothing to install.

```powershell
python -m feedcheck
```

Open http://127.0.0.1:8321 and click a parcel to lose it.

## Check it yourself

```powershell
python -m unittest                                 # 96 tests, under a minute
python -m evaluation.benchmark accuracy            # both rounds again, with today's code, about 2 minutes
python -m evaluation.benchmark speed               # 10,000 to 1,000,000 parcels, about 10 minutes, Windows only
python -m evaluation.crash_test                    # 1,000 kills, about 4 minutes
python -m evaluation.remove_checks                 # takes each safety check out; the tests must notice
```

The saved results are in [`evidence/`](evidence). Times are the middle of three runs on an Intel i5-12450H
laptop with 8 GB of memory, Windows 11. They vary: one million parcels took between 18 and 63 seconds.

## Credit

Only Python's standard library, SQLite and plain HTML, CSS and JavaScript. Checking data before publishing it is a known pattern
called [write, audit, publish](https://lakefs.io/blog/data-engineering-patterns-write-audit-publish/). The architecture picture was
drawn with [Rough.js](https://roughjs.com) and the Excalifont typeface. An AI coding assistant wrote most of the code and tests
under my direction.

[Decisions and mistakes](docs/decisions.md)

# Decisions

The first plan was a larger system. This is what was kept, cut and learned.

## Kept, and why

| Choice | Why | What would change it |
|---|---|---|
| Python's standard library and SQLite | One user, one computer, real transactions, nothing to install | Several people writing at once |
| A finished file is all or nothing | A half-read file gives a confident wrong number | None expected |
| The carrier's separate list is compared | Nothing inside a file shows what is missing from it | A better second source, such as warehouse scans |
| Up to 1% in doubt gives a range, above that nothing | Stopping for 2 parcels in 400 helps nobody. A wide range helps nobody either | An owner who needs a tighter or looser limit |
| Pages go into SQLite one at a time, and SQL compares them | The whole file is never in memory at once | None expected |
| A new field or hub name passes, and the report names it | The owner's choice on 31 December 2026. It used to stop the file, 40 of 40 times in the benchmark, though the rate does not use either one | A new field that turns out to change what an old one means |
| The delivery time under both names at once still stops the file | Nobody has said which of the two counts | A notice from the company that says so |
| Times in any zone are read if the zone is written out | `+00:00`, `.000Z` and `+01:00` name an exact moment, so nothing is guessed. The strict rule refused 10 of 85 new files for this alone. A time without a zone is still refused | A company that writes a wrong zone |
| Two copies with different delivery times count if both are on time, or both are late | Whichever copy is true, the result is the same | None expected |
| An ID with a space around it is in doubt | It is probably a second copy of a listed parcel. The third set of damage showed it was counted twice | None expected |
| A warning appears when the company calls more than 5% of its parcels unusable | Those parcels are left out, so a company could hide late ones there | An owner who picks another share |
| Copies of a parcel are compared only on the fields the rate uses | If a column is added halfway through a file, the second copy has it and the first has not | None expected |
| After a newer file is blocked, the old figure appears only when asked for, with a label | Yesterday's 50% could pass for today's | None expected |
| A person approves every repair, by name | Matching types do not prove matching meaning | None expected |
| An approval lapses if its notice or the reviewed pages change | The person approved that evidence and no other | None expected |

## Removed

| Removed | Why |
|---|---|
| Box for typed questions | A blind test asked 40 questions. It refused 9 of the 16 it should have answered, and three later trick questions got misleading answers. A date picker does the same job. The questions are kept in `evidence/question-box-probe.json` |
| AI helper that repairs refused files | Tested on 31 December 2026 and left out. On 120 new files it made 11 right repairs and 1 wrong one that passed every check, for about 25 seconds and 4,600 tokens a file. 37 lines of ordinary code made 15 right and none wrong. It stays in `evaluation/ai_repair.py` as an experiment |
| Command line | The page does everything it did |
| Separate files for mappings, manifests and snapshots | An approved row in the database is the mapping. A published run is the snapshot |
| Document search, several services, Rust | Three short notices and four parcels need none of them |

## Considered and rejected

- **React with animated components.** They need React and Tailwind, and they decorate more than they explain. A few lines of the
  browser's own transitions do the job.
- **A 3D machine** that moves the parcels. It was built and set aside, because the simple page is understood faster.
- **Showing the would-be percentage before approval.** A number on screen gets used, whatever the label says.

## What was learned from existing tools

| Looked at | What it taught | Used? |
|---|---|---|
| [Uber's data quality checks](https://www.uber.com/blog/operational-excellence-data-quality/) | Compare how complete the data is with a second source | Yes, the parcel list |
| [AWS Glue DatasetMatch](https://docs.aws.amazon.com/glue/latest/dg/dqdl-rule-types-DatasetMatch.html) | Match row by row, not only by total | Yes, by parcel |
| [dbt severity](https://docs.getdbt.com/reference/resource-configs/severity), [Soda](https://docs.soda.io/reference/contract-language-reference), [Great Expectations](https://github.com/fivetran/great_expectations) | Accept a small share of bad rows | Yes, 1%, but the reader sees what it does to the number |
| Worst-case bounds by [Charles Manski](https://cran.r-project.org/web/packages/attrition/readme/README.html), and [for missing rows](https://arxiv.org/abs/2004.04139) | The lowest and highest a figure can be | Yes, the range |
| [dlt](https://dlthub.com/docs/general-usage/schema-contracts) and [Airbyte](https://docs.airbyte.com/platform/using-airbyte/schema-change-management) | Accept new fields and log them | Yes, since 31 December 2026. The report names them in its warning |
| Faster JSON readers, DuckDB | Small or moderate speed gains for a new dependency | No |

## Assumptions that proved wrong

- *Python would complain about a field sent twice.* It keeps the last one silently, and the rate became 100%.
- *An approval for a field covers it for good.* It still applied after the notice changed or disappeared. Now it lapses.
- *A failed import is always visible.* Two kinds of damaged text crashed the import before anything was recorded, and the old
  figure looked current. They are now recorded as blocked.
- *It would beat strict SQL checks at avoiding wrong numbers.* It did not. When the SQL checks may give a range too, they matched the program on all 120 files of the newest set.
- *Every bad time looks bad.* A date of 1970 passed all the checks. The strict SQL checks caught it. Now it is a bad row.
- *A damaged row can only harm itself.* One field sent twice in one row stopped the whole file, even with a million others. Now only
  that parcel is in doubt.

- *Passing every check makes a repair safe.* One AI repair gave the time zone twice, my code subtracted both, and the wrong number passed.

## Open questions

1. How should a parcel that was never delivered count? Today a missing time stops the file. A real rate would probably call it late.
2. The plan asked for hand-written test cases that nobody involved had seen. They were never written: the AI assistant had read their
   descriptions, so its own versions would not be blind. The four sets of damage by separate AI authors are the nearest thing.
3. Claude noticed odd patterns, such as 25 parcels delivered on the exact second they were promised. A few simple statistics might do the
   same. That needs another new set of damage to test it fairly.

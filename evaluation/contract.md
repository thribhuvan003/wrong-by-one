# The feed, as the carrier describes it

This page was given to two independent authors who had not seen the program: one wrote damage for the files, one wrote a rival
set of SQL checks. Neither had read `feedcheck/`, the tests or the benchmark.

A carrier exports its shipments as pages of JSON text. The first page has cursor `None`; each page's `next` is the cursor of the
following page, and `null` on the last page.

```json
{"revision": "S1", "next": "c1", "items": [
  {"id": "P000001", "hub": "North", "due": "2026-12-15T10:00:00Z", "actual": "2026-12-15T09:55:00Z"}]}
```

- `revision` is the same on every page of one export.
- `id` is a stable shipment ID. `hub` is `North` or `South`. `due` is the promised moment. `actual` is the delivery moment.
  Times are UTC, to the second, always written like the ones above.
- The same row, word for word, may appear twice, even on different pages. It is one shipment.
- Separately from the pages, the carrier publishes a list of every shipment ID in the export, and a shorter list of the IDs whose
  rows it already knows to be unusable (their `actual` is not a time). It also says when the export was taken.
- No delivery can be later than the moment the export was taken.

**The question:** of the shipments promised on one UTC day (`due` on that day), how many were delivered at or before `due`? Leave
out the shipments the carrier has admitted are unusable. The answer is two whole numbers, for example 118 of 151.

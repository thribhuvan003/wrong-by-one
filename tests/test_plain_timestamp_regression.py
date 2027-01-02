"""Regression for PR #7: malformed timestamp types in the plain comparator."""
import json
import unittest

from feedcheck.plain import plain_report


def row(ident, delivered):
    return {
        "id": ident, "hub": "H1", "due": "2027-01-02T12:00:00Z",
        "delivered": delivered,
    }


class Source:
    def __init__(self, invalid):
        self.invalid = invalid

    def page(self, revision, cursor):
        if cursor is None:
            return json.dumps({
                "items": [
                    row("on-time", "2027-01-02T10:00:00Z"),
                    row("bad", self.invalid),
                ],
                "next": "second",
            })
        return json.dumps({
            "items": [row("late", "2027-01-03T00:00:00Z")],
            "next": None,
        })


class PlainTimestampRegression(unittest.TestCase):
    def test_invalid_delivered_value_is_skipped_without_losing_valid_rows(self):
        for invalid in (None, 123, 1.5, False, [], {}, "not a timestamp"):
            with self.subTest(invalid=invalid):
                self.assertEqual(
                    plain_report(Source(invalid), "revision", "delivered", "2027-01-02"),
                    {
                        "numerator": 1, "denominator": 2,
                        "eligible": ["late", "on-time"], "on_time": ["on-time"],
                        "display": "50.0%",
                    },
                )


if __name__ == "__main__":
    unittest.main()

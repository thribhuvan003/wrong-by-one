"""The repair form must not move a time twice when its format already names a zone."""
import unittest

from evaluation.ai_repair import read_time


class ReadTime(unittest.TestCase):
    def test_zone_in_the_text_is_not_shifted_again(self):
        # This was the one wrong AI repair: %z already carries +01:00, and a 60 minute
        # shift on top made the time look two hours early. The rule must be rejected.
        value = "2026-12-15T12:00:00+01:00"
        rule = {"field": "actual", "format": "%Y-%m-%dT%H:%M:%S%z", "minutes_ahead_of_utc": 60}
        self.assertEqual(read_time(value, rule), value)

    def test_zone_in_the_text_is_converted_without_a_shift(self):
        rule = {"field": "actual", "format": "%Y-%m-%dT%H:%M:%S%z", "minutes_ahead_of_utc": 0}
        self.assertEqual(read_time("2026-12-15T12:00:00+01:00", rule), "2026-12-15T11:00:00Z")

    def test_a_zone_less_time_still_takes_the_one_explicit_shift(self):
        rule = {"field": "due", "format": "%Y-%m-%d %H:%M", "minutes_ahead_of_utc": 60}
        self.assertEqual(read_time("2026-12-15 12:00", rule), "2026-12-15T11:00:00Z")

    def test_a_format_that_does_not_fit_is_left_alone(self):
        rule = {"field": "due", "format": "%Y-%m-%dT%H:%M:%S%z", "minutes_ahead_of_utc": 0}
        self.assertEqual(read_time("about noon", rule), "about noon")


if __name__ == "__main__":
    unittest.main()

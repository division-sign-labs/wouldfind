import unittest
from datetime import date, timedelta

from wouldfind.alert_example import RULES, load_records, required_events
from wouldfind.alerts import Event, Record, replay


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 4, 2)
        self.tomorrow = self.day + timedelta(days=1)
        self.a = Record("a", self.day, "City", "Rail", "https://example.org/a")
        self.b = Record("b", self.tomorrow, "News", "Rail", "https://example.org/b")
        self.event = Event("Station opens", self.day, self.day, {"a", "b"})

    def test_example(self):
        for name, (sent, caught, repeats, passed) in {
            "url": (6, 2, 4, True),
            "topic": (1, 1, 0, False),
            "official": (2, 2, 0, True),
        }.items():
            with self.subTest(rule=name):
                result = replay(RULES[name], load_records(), required_events())
                self.assertEqual(
                    (len(result.sent), len(result.on_time), len(result.repeats), result.passed),
                    (sent, caught, repeats, passed),
                )
                self.assertEqual(result.review, ())
                self.assertEqual(result.late, ())

    def test_no_coverage_is_a_miss(self):
        event = Event("No matching article", self.day, self.day, set())
        result = replay(RULES["url"], [], [event])
        self.assertFalse(result.passed)
        self.assertEqual(result.missed, (event,))

    def test_late_is_not_missing(self):
        result = replay(RULES["url"], [self.b], [self.event])
        self.assertEqual(result.late, (self.event,))
        self.assertFalse(result.missed)
        self.assertFalse(result.passed)

    def test_deadline_is_inclusive(self):
        event = Event("Station opens", self.day, self.tomorrow, {"b"})
        self.assertTrue(replay(RULES["url"], [self.b], [event]).passed)

    def test_unmapped_alert_needs_review(self):
        event = Event("Station opens", self.day, self.day, {"a"})
        result = replay(RULES["url"], [self.a, self.b], [event])
        self.assertTrue(result.passed)
        self.assertEqual(result.review, (self.b,))

    def test_only_prior_alerts_are_visible(self):
        seen = []

        def rule(record, sent):
            seen.append((record.id, tuple(item.id for item in sent)))
            return record.id == "b"

        c = Record("c", self.tomorrow, "Radio", "Rail", "https://example.org/c")
        replay(rule, [self.b, c, self.a], [self.event])
        self.assertEqual(seen, [("a", ()), ("b", ()), ("c", ("b",))])

    def test_ambiguous_or_invalid_input(self):
        with self.assertRaisesRegex(ValueError, "unique"):
            replay(RULES["url"], [self.a, self.a], [self.event])
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            replay(RULES["url"], [self.a], [self.event, self.event])
        with self.assertRaisesRegex(ValueError, "at least one"):
            replay(RULES["url"], [], [])
        with self.assertRaisesRegex(ValueError, "precedes its event"):
            replay(RULES["url"], [self.a], [Event("Future", self.tomorrow, self.tomorrow, {"a"})])
        with self.assertRaisesRegex(ValueError, "Deadline precedes"):
            replay(RULES["url"], [], [Event("Invalid", self.tomorrow, self.day, set())])


if __name__ == "__main__":
    unittest.main()

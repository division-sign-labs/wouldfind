import json
import unittest
from copy import deepcopy
from datetime import date

from wouldfind.alerts import Event, from_searches, replay
from wouldfind.compare import compare_prompts, compare_queries, freeze, run_prompts


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.a = {"url": "https://example.org/a", "text": "Price A"}
        self.b = {"url": "https://example.org/b", "text": "Price B"}
        self.base = {
            "task": "Price?",
            "as_of": "2026-05-01",
            "query": "price",
            "results": [self.a, self.b],
        }

    def test_changed_query_keeps_original_ranks(self):
        other = dict(self.base, query="price in May", results=[self.b, self.b])
        diff = compare_queries(self.base, other)
        self.assertEqual(diff["only_a"], [(1, self.a)])
        self.assertEqual(diff["shared"], [((2, self.b), (1, self.b))])
        self.assertFalse(diff["only_b"])

    def test_exa_capture(self):
        pack = {
            "request": {"query": "price", "contents": {"snapshotAsOf": "2026-05-01"}},
            "data": {"results": [self.a]},
        }
        other = deepcopy(pack)
        other["request"]["query"] = "price in May"
        other["data"]["results"] = [self.b]
        self.assertEqual(compare_queries(pack, other)["only_b"], [(1, self.b)])
        other["request"]["contents"]["snapshotAsOf"] = "2026-06-01"
        with self.assertRaisesRegex(ValueError, "as_of"):
            compare_queries(pack, other)
        other["data"]["error"] = "Timed out"
        with self.assertRaisesRegex(ValueError, "failed"):
            compare_queries(pack, other)

    def test_empty_and_broken_results(self):
        self.assertEqual(len(compare_queries(self.base, dict(self.base, results=[]))["only_a"]), 2)
        with self.assertRaisesRegex(ValueError, "URL"):
            compare_queries(self.base, dict(self.base, results=[{}]))
        with self.assertRaisesRegex(ValueError, "settings"):
            compare_queries(self.base, dict(self.base, settings={"limit": 2}))

    def test_prompt_adapter(self):
        calls = []

        def call(prompt, context, model, settings):
            calls.append((context, model, settings))
            return prompt + " reply"

        a, b = run_prompts(self.base, ["old", "new"], call, model="example")
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(json.loads(calls[0][0])["results"], [self.a, self.b])
        self.assertTrue(compare_prompts(a, b)["changed"])
        self.assertFalse(compare_prompts(a, a)["changed"])
        self.assertEqual(freeze(self.base), calls[0][0])

    def test_same_urls_alone_are_insufficient(self):
        a = dict(self.base, prompt="summarize", output="A", model="old")
        for b in (
            dict(a, model="new"),
            dict(a, settings={"temp": 2}),
            dict(a, results=[self.b, self.a]),
            dict(a, task="Other question?"),
            dict(a, results=[dict(self.a, text="Edited"), self.b]),
        ):
            with self.assertRaises(ValueError):
                compare_prompts(a, b)

    def test_search_to_alert(self):
        day = date(2026, 5, 1)
        records = from_searches([(day, self.base), (day, self.base)], "Pricing")
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].source, "example.org")
        event = Event("Price change", day, day, {records[0].id})
        check = replay(lambda row, sent: not sent, records, [event])
        self.assertTrue(check.passed)


if __name__ == "__main__":
    unittest.main()

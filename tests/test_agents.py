import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wouldfind import backtest
from wouldfind.report import to_html, to_text
from wouldfind.snapshot import index_path, request


class AgentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.options = {"out": self.root, "days": 2, "end": "2026-06-02"}
        self.first = "https://example.org/announcement"
        self.second = "https://example.org/update"
        for date in ("2026-06-01", "2026-06-02"):
            for query, url in [("primary", self.first), ("follow up", self.second)]:
                payload = request(query, date)
                page = {
                    "url": url,
                    "title": "Announcement" if url == self.first else "Update",
                    "highlights": ["Text"],
                }
                path = index_path(self.root, payload)
                path.write_text(json.dumps({"request": payload, "data": {"results": [page]}}))

    def test_branching_agent_counts_all_searches_and_only_selected_links(self):
        def agent(day, search):
            pages = search("primary")
            if day.day == 2 and pages[0]["title"] == "Announcement":
                return search("follow up")
            return pages

        with patch("wouldfind.search.http.client.HTTPSConnection") as http:
            seen = []
            r = backtest(
                "primary", agent, **self.options, on_progress=lambda *args: seen.append(args)
            )
            http.assert_not_called()
        self.assertEqual(len(seen), 4)
        self.assertEqual(r["urls"]["only_b"], 1)
        self.assertEqual(r["searches"]["after"]["calls"], 3)
        self.assertEqual(r["snapshot"]["cached"], 5)
        self.assertEqual(r["history"]["after"][1]["queries"], ["primary", "follow up"])
        self.assertEqual(r["history"]["after"][1]["selected"], [self.second])
        self.assertIn("Searches and selections", to_html(r))
        self.assertIn("Left out", to_text(r))

    def test_one_agent_returns_empty_feed_or_urls(self):
        def agent(day, search):
            if day.day == 1:
                return []
            return [row["url"] for row in search("primary")]

        r = backtest(agent, **self.options)
        self.assertEqual(r["summary"]["feed"]["quiet_days"], 1)
        self.assertEqual(r["summary"]["feed"]["later"], 1)
        self.assertEqual(r["snapshot"]["requests"], 1)
        self.assertNotIn("after", r)
        self.assertIn("Feed report", to_html(r))

    def test_misses_are_attributed_to_the_right_stage(self):
        def selected(day, search):
            first = search("primary")
            if day.day == 1:
                return []
            search("follow up")
            return first

        names = ["Not retrieved", "Not selected", "Late selection"]
        labels = {
            "events": [
                {"name": names[0], "date": "2026-06-01", "ids": ["https://example.org/other"]},
                {"name": names[1], "date": "2026-06-01", "ids": [self.second]},
                {"name": names[2], "date": "2026-06-01", "ids": [self.first]},
            ]
        }
        r = backtest(selected, labels=labels, **self.options)
        self.assertEqual(r["feed"]["missed"], 2)
        self.assertEqual(r["feed"]["late"], 1)
        for text in (to_html(r), to_text(r)):
            self.assertIn("Search never returned", text)
            self.assertIn("left out", text)
            self.assertIn("selected late", text)

    def test_cannot_reuse_a_tool_or_invent_an_unseen_url(self):
        saved = []

        def invalid(day, search):
            saved.append(search)
            return [self.first]

        with self.assertRaisesRegex(ValueError, "outside"):
            backtest(invalid, **self.options)
        with self.assertRaisesRegex(ValueError, "closed"):
            saved[0]("primary")

    @patch.dict("os.environ", {"EXA_API_KEY": "dummy"})
    @patch("wouldfind.search.http.client.HTTPSConnection")
    def test_tool_retry_does_not_duplicate_a_failed_paid_search(self, http):
        response = http.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"results": [], "warnings": ["incomplete"]}'

        def retrying_agent(day, search):
            for _ in range(3):
                try:
                    return search("uncached")
                except ValueError:
                    pass
            return []

        with self.assertRaisesRegex(ValueError, "agent search failed"):
            backtest(retrying_agent, go=True, max_usd="0.007", **self.options)
        self.assertEqual(http.return_value.request.call_count, 1)

    def test_cached_mutation_cannot_change_the_evidence(self):
        def agent(day, search):
            p = search("primary")
            p[0]["title"] = "Forged title"
            return p

        r = backtest(agent, **self.options)
        self.assertEqual(r["timeline"]["feed"][0]["title"], "Announcement")

    def test_shared_budget_and_per_day_limit(self):
        def twice(day, search):
            return search("primary") + search("follow up")

        with self.assertRaisesRegex(ValueError, "Daily search limit"):
            backtest(twice, **self.options, max_queries_per_day=1)
        with patch("wouldfind.search.http.client.HTTPSConnection") as http:
            with self.assertRaisesRegex(ValueError, "Missing saved"):
                backtest("uncached", **self.options)
            with self.assertRaisesRegex(ValueError, "Budget"):
                backtest("uncached", go=True, max_usd=0, **self.options)
            with self.assertRaises(TypeError):
                backtest("foo", go="false", max_usd=1, **self.options)
            http.assert_not_called()

    @patch.dict("os.environ", {"EXA_API_KEY": "test-key"})
    @patch("wouldfind.search.http.client.HTTPSConnection")
    def test_dates_pinned_and_shared_queries_reused(self, http):
        response = http.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"results":[]}'
        r = backtest("new", "new", go=True, max_usd="0.014", **self.options)
        bodies = [
            json.loads(call.kwargs["body"]) for call in http.return_value.request.call_args_list
        ]
        self.assertEqual(
            [b["contents"]["snapshotAsOf"] for b in bodies], ["2026-06-01", "2026-06-02"]
        )
        self.assertEqual(r["snapshot"]["estimated_usd"], "0.014")
        self.assertEqual(r["snapshot"]["cached"], 2)
        self.assertEqual(r["searches"]["before"]["calls"], r["searches"]["after"]["calls"])
        self.assertNotIn("test-key", json.dumps(r))

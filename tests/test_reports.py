import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from wouldfind.__main__ import main
from wouldfind.feeds import Item, compare_feeds
from wouldfind.progress import Progress
from wouldfind.report import to_html, to_text
from wouldfind.snapshot import build, plan
from wouldfind.summary import enrich, url_key


def item(id, day=1, title=None):
    return Item(id, date(2026, 6, day), title or f"Article {id}", "https://example.org/" + id)


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def cli(self, *args, status=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                rc = main(list(args))
            except SystemExit as exc:
                rc = exc.code
        self.assertEqual(rc, status, err.getvalue())
        return out.getvalue(), err.getvalue()

    def test_query_preview_one_feed(self):
        text, err = self.cli("snapshot", "weekly grants", "--days", "30", "--out", str(self.root))
        self.assertIn("Feed: weekly grants", text)
        self.assertNotIn("Feed B", text)
        self.assertIn("30 total", text)
        self.assertIn("$0.210", text)
        self.assertFalse(err)
        self.assertFalse(list(self.root.iterdir()))

    def test_local_single_feed_and_miss_check(self):
        path = self.root / "one.json"
        path.write_text(json.dumps([item("1").as_dict()]))
        events = self.root / "events.json"
        events.write_text(
            json.dumps({"events": [{"date": "2026-06-01", "name": "Missing", "ids": []}]})
        )
        data, _ = self.cli(
            "feeds", str(path), "--events", str(events), "--json", "--check", status=1
        )
        r = json.loads(data)
        self.assertNotIn("after", r)
        self.assertEqual(r["feed"]["missed"], 1)
        self.assertEqual(r["entries"][0]["feed"], None)
        self.assertIn("Missed", to_html(r))
        self.assertNotIn("switch", to_text(r))

    def test_replay_single_rule(self):
        src = self.root / "events.json"
        src.write_text(json.dumps([item("a").as_dict(), item("b").as_dict()]))
        rule = self.root / "rule.json"
        rule.write_text('{"include":["Article a"]}')
        out, _ = self.cli("replay", str(src), str(rule), "--json")
        self.assertEqual(json.loads(out)["summary"]["feed"]["unique"], 1)

    def test_unrelated_results_get_separate_columns_and_no_timing_claim(self):
        r = compare_feeds([item("x")], [item("y")])
        html = to_html(r)
        doc = Tags()
        doc.feed(html)
        self.assertIn("A only · You lose 1", html)
        self.assertIn("B only · You gain 1", html)
        self.assertIn("No overlap", html)
        self.assertNotIn("0 earlier", html)
        self.assertNotIn(" → absent", html)
        for tag in ["h1", "h2", "strong", "ul", "table", "th", "td", "time"]:
            self.assertIn(tag, doc.tags)
        self.assertNotIn("script", doc.tags)

    def test_shared_link_timing(self):
        r = compare_feeds(
            [item("x", 2), item("y"), item("z")], [item("x"), item("y", 4), item("z")]
        )
        for renderer in (to_html, to_text):
            output = renderer(r)
            self.assertIn("1 day earlier", output)
            self.assertIn("3 days later", output)
        self.assertEqual(r["ids"]["shared"], 3)
        self.assertIn("Same day", to_html(r))

    def test_same_day_without_empty_timing_counts(self):
        r = compare_feeds([item("x"), item("y")], [item("x")])
        for render in (to_html, to_text):
            self.assertIn("on the same day", render(r))
            self.assertNotIn("0 earlier", render(r))
        self.assertIn("B only · None", to_text(r, width=80))

    def test_progress_stays_on_one_terminal_line(self):
        stream = io.StringIO()
        stream.isatty = lambda: True
        with patch.dict("os.environ", {"COLUMNS": "48"}):
            progress = Progress(60, stream=stream)
            progress.start(0)
            for _ in range(60):
                progress.searching("A", "2026-06-01")
                progress.advance("A", "2026-06-01", 0)
            progress.finish()
        lines = stream.getvalue().splitlines()
        self.assertLess(max(map(len, lines)), 48)
        self.assertIn("Complete  60/60", lines[-1])

    def test_exact_repeat_and_title_match_are_separate(self):
        r = enrich(
            compare_feeds([item("a", 1, "News"), item("a", 2, "News"), item("b", 2, " NEWS ")])
        )
        self.assertEqual(r["summary"]["feed"]["unique"], 2)
        self.assertEqual(r["summary"]["feed"]["repeated_ids"], 1)
        self.assertEqual(len(r["possible_duplicates"]), 1)
        self.assertIn("Possible duplicates", to_html(r))

    def test_url_variant_of_a_listed_link_is_a_hint_not_a_match(self):
        listed = "https://blog.example.org/2026/06/release/"
        variant = "http://www.blog.example.org/2026/06/release?utm_source=feed#top"
        labels = {"events": [{"date": "2026-06-01", "name": "Release", "ids": [listed]}]}
        before = [Item(variant, date(2026, 6, 2), "Release", variant)]
        after = [Item(listed, date(2026, 6, 3), "Release", listed)]
        r = compare_feeds(before, after, labels)
        r["expected_events"] = labels["events"]
        enrich(r)
        self.assertEqual((r["before"]["missed"], r["after"]["missed"]), (1, 0))
        hint = {"event": "Release", "side": "before", "listed": listed, "found": variant}
        self.assertEqual(r["near_misses"], [{**hint, "date": "2026-06-02"}])
        self.assertIn("Possible label mismatches", to_text(r, width=80))
        self.assertIn("Possible label mismatches", to_html(r))

    def test_no_url_hint_when_the_exact_link_was_found(self):
        listed = "https://example.org/a"
        labels = {"events": [{"date": "2026-06-01", "name": "A", "ids": [listed]}]}
        feed = [
            Item(listed + "/", date(2026, 6, 1), "A", listed + "/"),
            Item(listed, date(2026, 6, 2), "A", listed),
        ]
        r = compare_feeds(feed, labels=labels)
        r["expected_events"] = labels["events"]
        self.assertEqual(enrich(r)["near_misses"], [])
        self.assertNotIn("Possible label mismatches", to_text(r, width=80))

    def test_url_hint_keeps_paths_and_real_parameters(self):
        key = url_key("https://a.org/x?id=7")
        self.assertEqual(url_key("http://www.a.org:80/x/?utm_medium=rss&id=7&fbclid=1#s"), key)
        for other in (
            "https://a.org/y",
            "https://a.org/x?id=8",
            "https://b.org/x?id=7",
            "https://a.org:8443/x?id=7",
            "not a url",
            "custom-id",
        ):
            self.assertNotEqual(url_key(other), key)

    def test_event_match_can_span_two_urls(self):
        labels = {"events": [{"date": "2026-06-01", "name": "One event", "ids": ["x", "y"]}]}
        r = enrich(compare_feeds([item("x")], [item("y")], labels))
        self.assertEqual(r["after"]["missed"], 0)
        self.assertEqual(r["ids"]["shared"], 0)
        self.assertIn("Different pages", to_html(r))

    def test_terminal_escaping_and_empty_inputs(self):
        r = compare_feeds([item("x", 1, "\x1b[2Jalert\nnews")], [])
        self.assertNotIn("\x1b", to_text(r, color=False))
        self.assertIn("\x1b[1m", to_text(r, color=True))
        self.assertIn("No results", to_html(compare_feeds([], [])))
        self.assertIn("no items", to_text(compare_feeds([])))
        self.assertIn("Feed report", to_html(compare_feeds([])))

    def test_compact_and_full_lists(self):
        r = compare_feeds([item(str(i)) for i in range(1, 20)])
        self.assertNotIn("Article 10", to_text(r))
        self.assertIn("Article 10", to_text(r, full=True))
        self.assertIn("https://example.org/10", to_text(r, full=True))

    @patch.dict("os.environ", {"EXA_API_KEY": "dummy"})
    def test_repeat_counts_quiet_days_and_single_replay(self):
        jobs, info = plan(["one"], 4, "2026-06-04", self.root)
        page = {"url": "https://example.org/item", "title": "Result"}

        def send(payload, key):
            news = (
                [page, dict(page, url="https://example.org/other")]
                if payload["contents"]["snapshotAsOf"].endswith("03")
                else [page]
            )
            return {"results": news}

        build(jobs, info, max_usd="0.03", send=send)
        args = ["snapshot", "one", "--end", "2026-06-04", "--days", "4", "--out", str(self.root)]
        out, err = self.cli(*args, "--json")
        self.assertFalse(err)
        report = json.loads(out)
        summary = report["summary"]["feed"]
        self.assertEqual(
            [summary[k] for k in ("unique", "first_day", "later", "quiet_days")], [2, 1, 1, 2]
        )
        self.assertEqual(summary["repeated_hits"], 3)
        self.assertEqual(report["searches"]["feed"]["hits"], 5)
        self.assertEqual(report["feed"]["repeats"], 0)
        self.assertEqual(summary["new_by_day"]["2026-06-02"], 0)
        self.assertIn("Repeated URLs", to_html(report))
        self.assertNotIn("Feed B", to_html(report))

    @patch.dict("os.environ", {"EXA_API_KEY": "dummy"})
    @patch("wouldfind.search.http.client.HTTPSConnection")
    def test_progress_is_separate_and_never_prints_keys(self, http):
        response = http.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"results":[]}'
        args = ["snapshot", "one", "--days", "2", "--go", "--max-usd", "0.02", "--out"]
        output, err = self.cli(*args, str(self.root / "a"))
        self.assertIn("0/2", err)
        self.assertIn("Complete  2/2", err)
        self.assertNotIn("Complete", output)
        self.assertNotIn("dummy", output + err)
        self.assertFalse(self.cli(*args, str(self.root / "b"), "--quiet")[1])
        data, err = self.cli(*args, str(self.root / "c"), "--json")
        self.assertFalse(err)
        self.assertEqual(json.loads(data)["snapshot"]["new_requests"], 2)
        response.status = 403
        _, err = self.cli(*args, str(self.root / "d"), status=2)
        self.assertIn("Stopped  0/2", err)
        self.assertNotIn("Complete", err)

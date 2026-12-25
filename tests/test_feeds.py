import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from wouldfind.__main__ import main
from wouldfind.feed_cli import EXAMPLES
from wouldfind.feeds import Item, apply_rule, compare_feeds
from wouldfind.formats import load_feed, read_json
from wouldfind.report import to_html


def cli(*args):
    output = io.StringIO()
    with redirect_stdout(output):
        rc = main(list(args))
    return rc, output.getvalue()


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.history, _ = load_feed(EXAMPLES / "history.jsonl")
        self.labels = read_json(EXAMPLES / "events.json")
        self.a = apply_rule(self.history, read_json(EXAMPLES / "current.json"))
        self.b = apply_rule(self.history, read_json(EXAMPLES / "proposed.json"))

    def test_demo(self):
        r = compare_feeds(self.a, self.b, self.labels)
        self.assertEqual(
            r["before"],
            {"items": 5, "missed": 0, "late": 2, "repeats": 1, "irrelevant": 1, "unreviewed": 0},
        )
        self.assertEqual(r["after"]["missed"], 1)
        self.assertEqual(r["after"]["items"], 2)
        self.assertEqual([row["days"] for row in r["changes"] if row["days"]], [-1, -2])
        self.assertEqual(r["changes"][2]["name"], "Request limit reduced")
        self.assertEqual(r["changes"][2]["change"], "dropped")

    def test_adding_a_source_recovers_miss(self):
        fixed = apply_rule(self.history, read_json(EXAMPLES / "fixed.json"))
        result = compare_feeds(self.a, fixed, self.labels)
        self.assertEqual(result["after"]["items"], 3)
        self.assertEqual(result["after"]["missed"], 0)
        self.assertEqual(result["after"]["late"], 0)
        self.assertEqual(result["after"]["repeats"], 0)

    def test_missed_by_both(self):
        labels = {"events": [{"name": "A gap", "ids": [], "date": "2026-06-08"}]}
        r = compare_feeds([], [], labels)
        self.assertEqual(r["changes"][0]["change"], "missed by both")
        self.assertEqual((r["before"]["missed"], r["after"]["missed"]), (1, 1))

    def test_absence_of_labels_never_claims_miss(self):
        r = compare_feeds([], self.b)
        self.assertFalse(r["has_labels"])
        self.assertEqual(r["after"]["unreviewed"], 2)
        self.assertEqual(r["after"]["irrelevant"], 0)
        self.assertTrue(all(row["change"] == "added" for row in r["changes"]))

    def test_deadline_inclusive_and_unequal_observations(self):
        later = Item("docs-v2", date(2026, 6, 2), "Delayed entry")
        self.labels["events"][0]["deadline"] = "2026-06-02"
        r = compare_feeds(self.b, [later], self.labels)
        self.assertEqual(r["changes"][0]["change"], "later")
        self.assertEqual(r["after"]["late"], 0)
        self.assertEqual(r["after"]["missed"], 2)

    def test_revisions_can_share_urls(self):
        one = Item("version1", date(2026, 1, 1), "old", "https://example.com/a")
        two = Item("version2", date(2026, 1, 1), "new", "https://example.com/a")
        self.assertEqual(apply_rule([one, two], {"unique_by": "url"}), [one])
        self.assertEqual(apply_rule([one, two], {"unique_by": "id"}), [one, two])
        self.assertEqual(compare_feeds([one, two], [one])["after"]["items"], 1)

    def test_limit_only_marks_shown_rows_as_seen(self):
        a = Item("one", date(2026, 1, 1), "one")
        b = Item("two", date(2026, 1, 1), "two")
        c = Item("two", date(2026, 1, 2), "two")
        self.assertEqual(apply_rule([c, a, b], {"limit_per_day": 1, "unique_by": "id"}), [a, c])

    def test_filter_and_unknown_fields(self):
        self.assertEqual(
            [
                i.id
                for i in apply_rule(
                    self.history,
                    {
                        "include": ["oRBIT"],
                        "exclude": ["launch", "adds", "exhibition", "postpones"],
                    },
                )
            ],
            ["limits"],
        )
        for rule in (
            {"includ": ["a"]},
            {"sources": "Docs"},
            {"limit_per_day": 0},
            {"unique_by": "unsupported"},
            {"include": [""]},
        ):
            with self.assertRaises(ValueError):
                apply_rule(self.history, rule)

    def test_bad_labels_fail(self):
        for e in (
            {"name": "a", "ids": ["docs-v2"], "date": "2026-06-02"},
            {"name": "a", "ids": ["x", "x"], "date": "2026-06-02"},
            {"name": "a", "ids": ["x"], "date": "2026-06-02", "deadline": "2026-01-01"},
        ):
            with self.assertRaises(ValueError):
                compare_feeds(self.a, self.b, {"events": [e]})
        with self.assertRaises(ValueError):
            compare_feeds(self.a, self.b, dict(self.labels, irrelevant=["docs-v2"]))

    def test_demo_exit_codes_and_json(self):
        self.assertIn("Scenario: Your app uses Orbit", cli("demo")[1])
        self.assertEqual(cli("demo", "--check")[0], 1)
        rc, out = cli("demo", "--fixed", "--check", "--json")
        self.assertEqual(rc, 0)
        result = json.loads(out)
        self.assertEqual(result["after"]["late"], 0)
        self.assertEqual(result["before"]["missed"], 1)
        self.assertEqual(result["changes"][1]["change"], "added")
        self.assertEqual(result["changes"][1]["after"]["source"], "Service status page")

    def test_cli_replay(self):
        args = [str(EXAMPLES / f) for f in ["history.jsonl", "current.json", "proposed.json"]]
        rc, content = cli(
            "replay", *args, "--events", str(EXAMPLES / "events.json"), "--check", "--json"
        )
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(content)["after"]["missed"], 1)

    def test_html_escapes_untrusted_fields(self):
        row = Item("1", date(2026, 1, 2), "<script>alert(1)</script>", "javascript:bad()")
        result = compare_feeds([], [row])
        result.update(names={"before": "a", "after": "b"}, description="test", notes=[])
        html = to_html(result)
        self.assertNotIn("<script>", html)
        self.assertNotIn("javascript:", html)
        self.assertIn("&lt;script&gt;", html)


class FileTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)

    def file(self, name, contents):
        p = self.root / name
        p.write_text(contents, encoding="utf-8")
        return p

    def test_csv_and_json_equivalent(self):
        a = self.file("a.csv", 'title,date,url\n"first, story",2026-01-02,https://example.org\n')
        b = self.file(
            "b.json", '[{"title":"first, story","date":"2026-01-02","url":"https://example.org"}]'
        )
        self.assertEqual(load_feed(a), load_feed(b))
        report = self.root / "report.html"
        rc, out = cli("feeds", str(a), str(b), "--json", "--html", str(report))
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["changes"][0]["change"], "same")
        self.assertIn("first, story", report.read_text())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli("feeds", str(a), str(b), "--html", str(report))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli("feeds", str(a), str(b), "--check")

    def test_xml_uses_utc(self):
        rss = self.file(
            "a.rss",
            """<rss version="2.0"><channel><title>Demo</title><item>
            <guid>a</guid><title>Day one</title><link>https://example.org/a</link>
            <pubDate>Mon, 01 Jun 2026 23:05:00 -0700</pubDate></item></channel></rss>""",
        )
        atom = self.file(
            "a.atom",
            """<feed xmlns="http://www.w3.org/2005/Atom"><title>Demo</title>
            <entry><id>a</id><title>Day one</title><updated>2026-06-02T06:05:00Z</updated>
            <link href="https://example.org/a"/></entry></feed>""",
        )
        self.assertEqual(load_feed(rss), load_feed(atom))
        self.assertEqual(load_feed(atom)[0][0].day, date(2026, 6, 2))
        self.assertIn("publication", cli("feeds", str(rss), str(atom))[1])

    def test_invalid_files(self):
        for value in (
            "<!DOCTYPE rss><rss/>",
            "<rss/>",
            "<rss>",
            "<feed><entry/></feed>",
            '{"id":"a","date":"2026-02-30","title":"x"}',
            "not json",
        ):
            with self.assertRaises(ValueError):
                load_feed(self.file("bad.jsonl", value))


if __name__ == "__main__":
    unittest.main()

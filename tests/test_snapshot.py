import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from wouldfind.__main__ import main
from wouldfind.snapshot import build, plan


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name) / "private"
        self.inputs = (["alpha", "beta"], 3, "2026-06-03", self.root)
        self.jobs, self.info = plan(*self.inputs)
        self.fake = Mock(
            return_value={
                "results": [
                    {
                        "url": "https://example.org/page",
                        "title": "Title",
                        "highlights": ["one", "two"],
                    }
                ]
            }
        )

    def test_default_preview_offline(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = main(
                [
                    "snapshot",
                    "alpha",
                    "beta",
                    "--days",
                    "90",
                    "--end",
                    "2026-06-03",
                    "--out",
                    str(self.root),
                    "--json",
                ]
            )
        self.assertEqual(rc, 0)
        preview = json.loads(out.getvalue())
        self.assertTrue(preview["preview"])
        self.assertEqual(preview["new_requests"], 180)
        self.assertEqual(preview["estimated_usd"], "1.260")
        self.assertFalse(self.root.exists())

    def test_bounds_and_budget(self):
        self.assertEqual((self.info["start"], self.info["end"]), ("2026-06-01", "2026-06-03"))
        for budget in (None, "0.041", "nan", "-1", "Inf"):
            with self.assertRaises(ValueError):
                build(self.jobs, self.info, max_usd=budget, send=self.fake)
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("wouldfind.search.Path.is_file", return_value=False),
            self.assertRaisesRegex(ValueError, "EXA_API_KEY"),
        ):
            build(self.jobs, self.info, max_usd=1, send=self.fake)
        self.fake.assert_not_called()
        self.assertFalse(self.root.exists())

    @patch.dict(os.environ, {"EXA_API_KEY": "example-do-not-store"})
    def test_capture_reuse_and_first_observation(self):
        a, b = build(self.jobs, self.info, max_usd=".042", send=self.fake)
        self.assertEqual(self.fake.call_count, 6)
        self.assertEqual(len(a), 1)
        self.assertEqual(a[0].day.isoformat(), "2026-06-01")
        self.assertEqual(a[0].text, "one\ntwo")
        self.assertEqual(a, b)
        for path in self.root.iterdir():
            self.assertNotIn("example-do-not-store", path.read_text())
        jobs, info = plan(*self.inputs)
        self.assertEqual(info["new_requests"], 0)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(build(jobs, info, send=self.fake), [a, b])
        self.assertEqual(self.fake.call_count, 6)
        _, more = plan(["alpha", "gamma"], 4, "2026-06-04", self.root)
        self.assertEqual(more["new_requests"], 5)

    @patch.dict(os.environ, {"EXA_API_KEY": "test"})
    def test_interrupted_capture_is_resumable(self):
        self.fake.side_effect = [
            {"results": []},
            {"results": [], "notices": [{"code": "SOMETHING"}]},
        ]
        with self.assertRaisesRegex(ValueError, "flagged"):
            build(self.jobs, self.info, max_usd=1, send=self.fake)
        self.assertEqual(self.fake.call_count, 2)
        jobs, info = plan(*self.inputs)
        self.assertEqual(info["new_requests"], 5)
        self.fake.side_effect = None
        first, second = build(jobs, info, max_usd=".035", send=self.fake)
        self.assertEqual(first[0].day.isoformat(), "2026-06-02")
        self.assertEqual(second[0].day.isoformat(), "2026-06-01")

    @patch.dict(os.environ, {"EXA_API_KEY": "test"})
    def test_stop_after_higher_reported_cost(self):
        self.fake.return_value = {"results": [], "costDollars": {"total": 0.04}}
        with self.assertRaisesRegex(ValueError, "Budget"):
            build(self.jobs, self.info, max_usd=".042", send=self.fake)
        self.assertEqual(self.fake.call_count, 1)

    def test_preview_does_not_pass_a_check(self):
        data = self.root.parent / "events.json"
        data.write_text(json.dumps({"events": [{"name": "News", "date": "2026-06-02", "ids": []}]}))
        with redirect_stdout(io.StringIO()):
            status = main(
                [
                    "snapshot",
                    "alpha",
                    "beta",
                    "--out",
                    str(self.root),
                    "--end",
                    "2026-06-03",
                    "--events",
                    str(data),
                    "--check",
                ]
            )
        self.assertEqual(status, 2)
        self.assertFalse(self.root.exists())

    @patch.dict(os.environ, {"EXA_API_KEY": "test"})
    def test_cli_replays_cached_results_without_key(self):
        build(self.jobs, self.info, max_usd="0.042", send=self.fake)
        out = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), redirect_stdout(out):
            rc = main(
                [
                    "snapshot",
                    "alpha",
                    "beta",
                    "--out",
                    str(self.root),
                    "--end",
                    "2026-06-03",
                    "--days",
                    "3",
                    "--json",
                ]
            )
        self.assertEqual(rc, 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report["snapshot"]["cached"], 6)
        self.assertEqual(report["changes"][0]["change"], "same")
        self.assertEqual(report["before"]["items"], 1)

    @patch.dict(os.environ, {"EXA_API_KEY": "test"})
    def test_invalid_cache_stops_before_spending(self):
        self.root.mkdir()
        self.jobs[-1][-1].write_text('{"request": {}}')
        jobs, info = plan(*self.inputs)
        with self.assertRaisesRegex(ValueError, "Cached request"):
            build(jobs, info, max_usd="1", send=self.fake)
        self.fake.assert_not_called()

    @patch.dict(os.environ, {"EXA_API_KEY": "test"})
    def test_invalid_destination_stops_before_spending(self):
        self.root.write_text("ordinary file")
        with self.assertRaises(OSError):
            build(self.jobs, self.info, max_usd="1", send=self.fake)
        self.fake.assert_not_called()

    def test_validate_inputs(self):
        for qs, days, end in [
            (["a", "a"], 3, "2026-06-01"),
            (["a", "b"], 0, None),
            (["a", "b"], 2, "2999-01-01"),
            (["a", "b"], 1, "2026-02-31"),
        ]:
            with self.assertRaises(ValueError):
                plan(qs, days, end, self.root)


if __name__ == "__main__":
    unittest.main()

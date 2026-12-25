"""Exercise the CLI with the Exa HTTP boundary replaced by local fixtures."""

import io
import json
import os
import shlex
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from wouldfind.__main__ import main
from wouldfind.search import exa_key

TARGET = "https://blog.python.org/2026/12/python-3153-31411/"


class QuickstartTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(tmp.name)
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        http = patch("wouldfind.search.http.client.HTTPSConnection")
        self.connect = http.start()
        self.addCleanup(http.stop)
        self.conn = self.connect.return_value
        self.conn.getresponse.side_effect = self.response

    def response(self):
        body = json.loads(self.conn.request.call_args.kwargs["body"])
        day = body["contents"]["snapshotAsOf"]
        second = "Insider" in body["query"]
        pages = [{"url": "https://example.org/shared"}]
        if day >= ("2026-12-09" if second else "2026-12-11"):
            pages.append({"url": TARGET, "title": "Release"})
        if not second:
            pages.append({"url": "https://example.org/only-a"})
        resp = Mock(status=200)
        resp.read.return_value = json.dumps({"results": pages}).encode()
        return resp

    def cli(self, *args, status=0):
        text = io.StringIO()
        with redirect_stdout(text), redirect_stderr(text):
            try:
                result = main(list(args))
            except SystemExit as exc:
                result = exc.code
        self.assertEqual(result, status, text.getvalue())
        return text.getvalue()

    def test_free_preview(self):
        self.assertEqual(self.cli(), self.cli("snapshot"))
        preview = json.loads(self.cli("snapshot", "--json"))
        self.assertEqual(preview["estimated_usd"], "0.098")
        self.assertEqual(preview["new_requests"], 14)
        self.assertEqual(preview["events"][0]["ids"], [TARGET])
        self.assertFalse(any(Path(".").iterdir()))
        self.connect.assert_not_called()

    def test_preview_command_preserves_custom_queries_and_controls(self):
        args = ["snapshot", "today's updates", "new releases", "--days", "2", "--out", "my files"]
        output = self.cli(*args)
        cmd = shlex.split(output.split("Run: ")[-1])
        self.assertEqual(cmd[:6], ["python3", "-m", "wouldfind", *args[:3]])
        self.assertIn("--end", cmd)
        self.assertIn("my files", cmd)
        self.assertEqual(cmd[-3:], ["--go", "--max-usd", "0.028"])
        self.connect.assert_not_called()

    def test_key_and_budget_required_before_new_requests(self):
        paid = ["snapshot", "--go", "--max-usd"]
        self.assertIn("EXA_API_KEY", self.cli(*paid, "0.10", status=2))
        Path(".env").write_text("EXA_API_KEY=local-value\n")
        self.assertIn("--max-usd", self.cli(*paid, "0.09", status=2))
        self.cli("snapshot", "--go", status=2)
        self.cli("snapshot", "one", "two", "three", status=2)
        self.cli("snapshot", "--max-usd", "1")
        self.connect.assert_not_called()

    def test_read_only_the_key(self):
        Path(".env").write_text(
            'OTHER=$(touch unexpected)\nexport EXA_API_KEY = "local-value" # note\n'
        )
        self.assertEqual(exa_key(), "local-value")
        self.assertFalse(Path("unexpected").exists())
        self.assertNotIn("OTHER", os.environ)
        os.environ["EXA_API_KEY"] = "from-env"
        self.assertEqual(exa_key(), "from-env")

    def test_bad_file_does_not_expose_key(self):
        for raw in ("'example-secret", "example-secret extra", ""):
            Path(".env").write_text("EXA_API_KEY=" + raw)
            msg = self.cli("snapshot", "--go", "--max-usd", "0.10", status=2)
            self.assertNotIn("example-secret", msg)
        self.connect.assert_not_called()

    def test_paid_path_and_free_replay(self):
        Path(".env").write_text("EXA_API_KEY=local-value\n")
        text = self.cli("snapshot", "--go", "--max-usd", "0.10", "--check")
        self.assertIn("Feed A: 2026-12-11 (late)", text)
        self.assertIn("Feed B: 2026-12-09 (by deadline)", text)
        self.assertEqual(self.conn.request.call_count, 14)
        for call in self.conn.request.call_args_list:
            self.assertEqual(call.args[:2], ("POST", "/search"))
            self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer local-value")
            self.assertIn("snapshotAsOf", json.loads(call.kwargs["body"])["contents"])
        Path(".env").unlink()
        saved = list(Path("runs/snapshots").glob("*.json"))
        self.assertEqual(len(saved), 14)
        report = self.cli("snapshot", "--html", "runs/report.html", "--json")
        cached = json.loads(report)
        self.assertEqual(cached["urls"]["only_a"], 1)
        self.assertEqual(cached["urls"]["b_earlier"], 1)
        self.assertEqual(cached["snapshot"]["estimated_usd"], "0.000")
        self.assertEqual(cached["snapshot"]["cached"], 14)
        self.assertIn("Mode: Offline replay", self.cli())
        self.assertEqual(self.conn.request.call_count, 14)
        html = Path("runs/report.html").read_text()
        self.assertIn('datetime="2026-12-11"', html)
        self.assertIn('<span class="tag late">Late</span>', html)
        self.assertIn("2 days earlier", html)
        for value in [text, report] + [
            p.read_text() for p in Path("runs").rglob("*") if p.is_file()
        ]:
            self.assertNotIn("local-value", value)

    def test_empty_results_are_misses_even_if_both_feeds_agree(self):
        os.environ["EXA_API_KEY"] = "test"
        self.conn.getresponse.side_effect = None
        self.conn.getresponse.return_value.status = 200
        self.conn.getresponse.return_value.read.return_value = b'{"results":[]}'
        text = self.cli("snapshot", "--go", "--max-usd", "0.10", "--check", status=1)
        self.assertIn("Feed A: missed", text)
        self.assertIn("Feed B: missed", text)

    def test_wrong_plan_never_falls_back_to_live_search(self):
        os.environ["EXA_API_KEY"] = "test"
        self.conn.getresponse.side_effect = None
        self.conn.getresponse.return_value.status = 403
        text = self.cli("snapshot", "--go", "--max-usd", "0.10", status=2)
        self.assertIn("Snapshot", text)
        self.assertIn("Developer", text)
        self.assertEqual(self.conn.request.call_count, 1)
        self.assertFalse(list(Path("runs").rglob("*.json")))

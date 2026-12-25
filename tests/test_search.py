import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from wouldfind.compare import compare_queries
from wouldfind.search import capture_pair, request


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.out = Path(self.folder.name) / "capture"
        self.queries = ["alpha", "beta"]
        self.cutoff = "2026-07-02"
        self.fake = Mock(return_value={"results": [{"url": "https://example.com/"}]})
        self.output = io.StringIO()
        log = redirect_stdout(self.output)
        log.__enter__()
        self.addCleanup(log.__exit__, None, None, None)

    def test_default_does_not_spend_or_create_files(self):
        self.assertIsNone(capture_pair(self.queries, self.cutoff, self.out, send=self.fake))
        self.fake.assert_not_called()
        self.assertFalse(self.out.exists())
        self.assertIn("Preview", self.output.getvalue())

    @patch.dict(os.environ, {"EXA_API_KEY": "not-a-real-credential"})
    def test_saved_capture_is_reusable(self):
        paths = capture_pair(self.queries, self.cutoff, self.out, go=True, send=self.fake)
        self.assertEqual(self.fake.call_count, 2)
        for call in self.fake.call_args_list:
            self.assertEqual(call.args[0]["contents"]["snapshotAsOf"], self.cutoff)
        inputs = [p.read_text() for p in paths]
        self.assertNotIn("not-a-real-credential", "".join(inputs))
        self.assertEqual(len(compare_queries(*map(json.loads, inputs))["shared"]), 1)
        with self.assertRaises(FileExistsError):
            capture_pair(self.queries, self.cutoff, self.out, go=True, send=self.fake)
        self.assertEqual(self.fake.call_count, 2)

    @patch.dict(os.environ, {"EXA_API_KEY": "example"})
    def test_warning_stops_comparison(self):
        self.fake.return_value = {"results": [], "warnings": ["unsupported"]}
        with self.assertRaisesRegex(ValueError, "flagged"):
            capture_pair(self.queries, self.cutoff, self.out, go=True, send=self.fake)
        self.assertEqual(self.fake.call_count, 1)
        self.assertFalse(list(self.out.glob("*.json")))

    def test_input_checks(self):
        self.assertNotIn("snapshotAsOf", request("web")["contents"])
        for cutoff in ("2026-17-24", "2999-07-03"):
            with self.assertRaises(ValueError):
                request("web", cutoff)
        with self.assertRaises(ValueError):
            capture_pair(["a", "a"], None, self.out, send=self.fake)
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("wouldfind.search.Path.is_file", return_value=False),
            self.assertRaisesRegex(ValueError, "EXA_API_KEY"),
        ):
            capture_pair(self.queries, None, self.out, go=True, send=self.fake)
        self.fake.assert_not_called()

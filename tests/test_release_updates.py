"""Release checks use a synthetic feed and temporary preferences, including CLI runs."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import release_updates as updates


def release(version="2.10.0", body="Release notes"):
    return dict(tag_name="v" + version, html_url=updates.TAG_URL + version,
                draft=False, prerelease=False, body=body)


class UpdateTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, AI_USAGE_HUB_DATA_DIR=str(self.root), AI_USAGE_HUB_OFFLINE="0"))
        self.now = stack.enter_context(patch.object(updates.time, "time", return_value=2_000_000_000))
        opener = stack.enter_context(patch.object(updates, "build_opener"))
        self.open = opener.return_value.open
        self.response = self.open.return_value.__enter__.return_value
        self.response.status = 200
        self.response.geturl.return_value = updates.FEED
        self.feed(release())

    def feed(self, data):
        self.response.read.return_value = json.dumps(data).encode()

    def test_version_and_request(self):
        with (ROOT / "Info.plist").open("rb") as file:
            self.assertEqual(updates.CURRENT_VERSION, plistlib.load(file)["CFBundleShortVersionString"])
        state = updates.run()
        self.assertTrue(state["available"])
        request, = self.open.call_args.args
        self.assertEqual(request.full_url, "https://api.github.com/repos/BeztBL/Aster/releases/latest")
        self.assertIsNone(request.data)
        self.assertIsNone(request.get_header("Authorization"))
        self.assertEqual(self.open.call_args.kwargs["timeout"], 5)
        self.response.read.assert_called_once_with(updates.MAX_BYTES + 1)
        self.assertEqual(updates.run(), state)
        self.open.assert_called_once()

    def test_numeric_comparison_and_notes(self):
        self.feed(release("2.10.0", "| downloads |\r\n### 更新内容\r\n- **新功能**\u202e [查看](https://invalid/)\n"))
        with patch.object(updates, "CURRENT_VERSION", "2.9.9"):
            result = updates.run()
            self.assertTrue(result["available"])
            self.assertEqual(result["notes"], "更新内容\n- 新功能  查看")
            for version in ("2.9.9", "2.9.8", "1.99.99"):
                self.feed(release(version))
                self.assertFalse(updates.run("check")["available"])

    def test_manual_checks_disable_and_dismissal(self):
        self.assertFalse(updates.run("disable")["enabled"])
        self.assertFalse(updates.run()["enabled"])
        self.open.assert_not_called()
        manual = updates.run("check")
        self.assertTrue(manual["available"])
        self.assertFalse(manual["enabled"])
        self.assertTrue(updates.run("enable")["enabled"])
        self.assertTrue(updates.run("dismiss")["dismissed"])
        self.now.return_value += updates.INTERVAL
        self.assertTrue(updates.run()["dismissed"])
        self.assertFalse(updates.run("check")["dismissed"])
        updates.run("dismiss")
        self.feed(release("2.11.0"))
        self.now.return_value += updates.INTERVAL
        self.assertFalse(updates.run()["dismissed"])
        with self.assertRaises(ValueError):
            updates.run(["check"])

    def test_bad_payload_never_overwrites_last_good_release(self):
        known = updates.run()
        for bad in [None, [], dict(release(), draft=True), dict(release(), prerelease=True),
                    dict(release(), html_url="https://example.com"), dict(release(), body=[]),
                    release("2.10.0-beta"), release("02.2.2"), release("２.２.２"), release("1/2/3")]:
            self.feed(bad)
            self.assertEqual(updates.run("check"), dict(known, error="unavailable"))
        self.response.read.return_value = b"x" * (updates.MAX_BYTES + 1)
        self.assertEqual(updates.run("check")["error"], "unavailable")
        self.feed(release("3.0.0"))
        self.response.geturl.return_value = "https://example.com"
        self.assertEqual(updates.run("check"), dict(known, error="unavailable"))

    def test_retry_offline_and_isolated_cli(self):
        known = updates.run()
        self.open.side_effect = TimeoutError()
        self.now.return_value += updates.INTERVAL
        self.assertEqual(updates.run(), dict(known, error="unavailable"))
        self.now.return_value += updates.RETRY - 1
        self.assertEqual(updates.run()["error"], "unavailable")
        self.assertEqual(self.open.call_count, 2)
        self.now.return_value += 1
        self.open.side_effect = None
        self.assertEqual(updates.run()["error"], "")
        os.environ["AI_USAGE_HUB_OFFLINE"] = "1"
        self.assertEqual(updates.run("check")["error"], "offline")
        self.assertEqual(self.open.call_count, 3)
        output = subprocess.check_output([sys.executable, "-B", "-I", str(ROOT / "release_updates.py"), "poll"],
                                         cwd=self.root)
        self.assertEqual(json.loads(output)["error"], "offline")
        self.assertEqual(json.loads(output)["version"], known["version"])

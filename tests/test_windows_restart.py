"""Exercise the Windows adapter without closing any application."""
from pathlib import Path
import os
import unittest
from unittest.mock import Mock, patch, call

import win_codex_restart as restart
from desktop_accounts import AccountError


class RestartTests(unittest.TestCase):
    def test_manual_mode_and_nonstandard_home_do_not_touch_desktop(self):
        with patch.dict(os.environ, AI_USAGE_HUB_MANUAL_RESTART="1"):
            self.assertFalse(restart.available(Path.home() / ".codex"))
        self.assertFalse(restart.available(Path.home() / ".other-home"))

    def test_restart_one_verified_owner_after_commit(self):
        events = Mock()
        events.commit.return_value = {"accounts": []}
        events.open.return_value = True
        with patch.object(restart, "_windows", return_value=[("owner", True)]), \
                patch.object(restart, "_quit", events.quit), patch.object(restart, "_open", events.open):
            result = restart._apply(events.commit, "item")
        self.assertEqual(result["desktopStatus"], "restarted")
        self.assertEqual(events.mock_calls, [call.quit("owner"), call.commit(), call.open("item")])

    def test_multiple_instances_or_veto_prevent_writes(self):
        for windows in [[(1, True), (2, True)], [(1, False)]]:
            commit = Mock()
            with patch.object(restart, "_windows", return_value=windows), \
                    patch.object(restart, "_quit", side_effect=OSError()) as quit_app, \
                    patch.object(restart, "_open") as launch:
                with self.assertRaisesRegex(AccountError, "desktop_busy"):
                    restart._apply(commit, None)
            self.assertEqual(quit_app.call_count, int(len(windows) == 1))
            commit.assert_not_called()
            launch.assert_not_called()

    def test_failed_commit_restores_only_a_previously_open_app(self):
        for windows in ([], [(1, True)]):
            with patch.object(restart, "_windows", return_value=windows), patch.object(restart, "_quit"), \
                    patch.object(restart, "_open", return_value=True) as launch:
                with self.assertRaisesRegex(AccountError, "conflict"):
                    restart._apply(Mock(side_effect=AccountError("conflict")), "app")
            self.assertEqual(launch.call_count, len(windows))

    def test_no_false_success_if_relaunch_cannot_be_confirmed(self):
        with patch.object(restart, "_windows", return_value=[]), patch.object(restart, "_open", return_value=False):
            self.assertEqual(restart._apply(dict, "app")["desktopStatus"], "unconfirmed")

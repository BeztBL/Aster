"""Windows floating meter controller with no Tk window, service or background poller."""

import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import win_panel


def usage(tokens):
    return {"scopes": {"all": {"ranges": {"today": {"totalTokens": tokens}}}}}


class FloatingPanelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.server = Mock(stopping=threading.Event(), engine_lock=threading.Lock())
        self.scan, self.open = Mock(), Mock()
        widgets = patch.object(win_panel, "Widget", autospec=True)
        self.widget = widgets.start()
        self.addCleanup(widgets.stop)
        self.widget.return_value.start.return_value = True

    def panel(self):
        app = win_panel.FloatingPanel(self.folder, self.server, self.scan,
                                      lambda: {"lang": "zh"}, self.open, Mock())
        # Exercise the real widget callbacks synchronously. Refresh is tested separately.
        app._launch = lambda callback, *args: None if callback == app._refresh else callback(*args)
        self.addCleanup(app.close)
        return app

    def test_move_shutdown_restore_and_hide(self):
        first = self.panel()
        first.restore()
        self.widget.assert_not_called()
        first.set_enabled(True)
        first.set_enabled(True)
        self.assertEqual(self.widget.call_count, 1)
        hooks = self.widget.call_args.kwargs
        hooks["on_open"]()
        self.open.assert_called_once_with()
        hooks["on_move"](-1080, 55)
        first.close()
        self.assertTrue(first.stopped.is_set())
        self.assertFalse(first.enabled)
        self.widget.return_value.stop.assert_called_once_with()
        self.assertEqual(json.loads(first.path.read_text(encoding="utf-8")),
                         {"enabled": True, "position": [-1080, 55]})
        second = self.panel()
        second.restore()
        self.assertTrue(second.enabled)
        self.assertEqual(self.widget.call_args.kwargs["position"], (-1080, 55))
        self.widget.call_args.kwargs["on_hide"]()
        self.assertFalse(second.enabled)
        self.assertFalse(self.server.stopping.is_set())
        third = self.panel()
        third.restore()
        self.assertEqual(self.widget.call_count, 2)
        self.assertFalse(third.enabled)
        self.assertEqual(third.position, (-1080, 55))

    def test_unavailable_tk_does_not_mark_an_unsuccessful_start_enabled(self):
        app = self.panel()
        self.widget.return_value.start.return_value = False
        with self.assertRaises(OSError):
            app.set_enabled(True)
        self.widget.return_value.stop.assert_called_once_with()
        self.assertFalse(app.enabled)
        self.assertFalse(app.path.exists())
        app.path.write_text('{"enabled":true,"position":[true,12]}', encoding="utf-8")
        app.restore()
        self.assertIsNone(self.widget.call_args.kwargs["position"])
        self.assertFalse(app.enabled)

    def test_write_failure_stops_new_window(self):
        app = self.panel()
        with patch.object(win_panel, "atomic_write_text", side_effect=OSError()):
            with self.assertRaises(OSError):
                app.set_enabled(True)
        self.assertFalse(app.enabled)
        self.widget.return_value.stop.assert_called_once_with()

    @patch.object(win_panel.locale, "getlocale", return_value=("en_US", "UTF-8"))
    @patch.object(win_panel.time, "monotonic", return_value=100)
    def test_refresh_reuses_recent_observation_and_survives_quota_failure(self, clock, _locale):
        app = self.panel()
        panel = self.widget.return_value

        def poll_once():
            stopped = threading.Event()
            stopped.wait = Mock(side_effect=lambda timeout: stopped.set())
            app._refresh(panel, stopped)
            stopped.wait.assert_called_once()

        app.observe(usage(1_234_567))
        clock.return_value = 122
        quota = self.server.accounts.handle
        quota.return_value = {"accounts": [{"kind": "account", "active": True, "five": 0}]}
        poll_once()
        quota.assert_called_once_with({"action": "pollQuota", "scope": "active"})
        self.scan.assert_not_called()
        panel.update.assert_called_once_with({"tokens": "1.23M", "quota": 0, "lang": "zh"})
        clock.return_value = 131
        quota.side_effect = OSError()
        self.scan.return_value = usage(908)
        poll_once()
        self.scan.assert_called_once_with()
        panel.update.assert_called_with({"tokens": "908", "quota": None, "lang": "zh"})

    @patch.object(win_panel.time, "time", return_value=100)
    def test_only_active_valid_five_hour_balance_is_shown(self, _now):
        row = {"active": True, "kind": "account", "five": 83.6, "reset5": 101}
        prior = dict(row, active=False, five=92)
        self.assertEqual(win_panel.remaining({"accounts": [prior, row]}), 84)
        for fields in ({"stale": True}, {"needsLogin": True}, {"failed": True}, {"kind": "api"},
                       {"active": False}, {"reset5": 100}, {"reset5": 10}, {"five": False},
                       {"five": -1}, {"five": 101}, {"five": None}):
            with self.subTest(fields=fields):
                self.assertIsNone(win_panel.remaining({"accounts": [prior, {**row, **fields}]}))

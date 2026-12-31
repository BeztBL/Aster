"""Exercise the optional Windows meter without opening a real desktop window."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import win_widget as widget


class MeterTests(unittest.TestCase):
    def test_dpi_and_clamping_after_a_display_is_removed(self):
        self.assertEqual(widget._placement((0, 0, 1920, 1040, 144), None, ()), ((1434, 914), 1.5))
        self.assertEqual(widget._placement((-1920, 40, 1920, 1040, 120), (-100, -6), ()),
                         ((-380, 40), 1.25))
        self.assertEqual(widget._placement(None, (-1920, 2400), (1280, 720)), ((0, 656), 1))

    def test_only_display_values_are_kept_and_unknown_is_not_zero(self):
        self.assertEqual(widget._values({"tokens": "2M", "quota": 0, "lang": "en", "h": "ignore"}),
                         ("2M", 0, True))
        for value in (None, True, "0", -5, 101):
            self.assertIsNone(widget._values({"quota": value})[1])

    def test_optional_tk_failure_and_safe_stop(self):
        meter = widget.Widget(Mock(), Mock(), Mock())
        with patch.object(widget.os, "name", "nt"), patch.object(meter, "_show", side_effect=ImportError()):
            self.assertFalse(meter.start())
            meter.stop()
            meter.stop()
            self.assertFalse(meter._thread.is_alive())

    def test_repeated_start_is_single_instance_and_updates_keep_latest(self):
        meter = widget.Widget(Mock(), Mock(), Mock())

        def loop():
            meter._ready.set()
            meter._closed.wait(5)

        with patch.object(widget.os, "name", "nt"), patch.object(meter, "_show", side_effect=loop) as show:
            try:
                self.assertTrue(meter.start())
                self.assertTrue(meter.start())
                show.assert_called_once_with()
                meter.update({"tokens": "1K", "quota": 90})
                meter.update({"tokens": "2K", "quota": None})
                self.assertEqual(meter._values, ("2K", None, False))
            finally:
                meter.stop()
            self.assertFalse(meter._thread.is_alive())

    def test_drag_does_not_open_or_close_and_click_does_not_move(self):
        opened, hidden, moved = Mock(), Mock(), Mock()
        owner = widget.Widget(opened, hidden, moved, work_area=lambda _: (0, 0, 1280, 720, 96))
        root, canvas = Mock(), Mock()
        view = widget._Window(owner, root, canvas)
        view.restore((100, 200))

        def mouse(x, y, dx=0, dy=0):
            return SimpleNamespace(x=x, y=y, x_root=100 + x + dx, y_root=200 + y + dy)

        view.down(mouse(50, 20))
        view.motion(mouse(50, 20, 46, 18))
        view.up(mouse(50, 20, 2000, 30))
        moved.assert_called_once_with(976, 230)
        opened.assert_not_called()
        hidden.assert_not_called()
        view.down(mouse(50, 20))
        view.up(mouse(50, 20, 1, 1))
        opened.assert_called_once_with()
        moved.assert_called_once()
        with patch.object(view, "hide") as hide:
            view.down(mouse(283, 32))
            view.up(mouse(283, 32))
            hide.assert_called_once_with()
            opened.assert_called_once()

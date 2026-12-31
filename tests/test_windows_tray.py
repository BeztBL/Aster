"""Exercise the real Win32 message loop without launching a browser or reading usage data."""
import os
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import win_tray as tray


class TrayClickTests(unittest.TestCase):
    def test_double_click_generates_only_one_open(self):
        accept = tray._tray_open_clicks(500)
        with patch.object(tray.time, "monotonic", side_effect=[10, 10.1, 10.3, 10.6]):
            self.assertTrue(accept(tray.WM_LBUTTONUP))
            self.assertFalse(accept(tray.WM_LBUTTONDBLCLK))
            self.assertFalse(accept(tray.WM_LBUTTONUP))
            self.assertFalse(accept(tray.WM_RBUTTONUP))
            self.assertTrue(accept(tray.WM_LBUTTONUP))


@unittest.skipUnless(os.name == "nt", "Win32 message loop")
class WindowsTrayTests(unittest.TestCase):
    def test_tray_dispatches_open_ledger_and_quit(self):
        import ctypes
        from ctypes import wintypes

        opened, report, quit_app = (threading.Event() for _ in range(3))
        user = ctypes.WinDLL("user32", use_last_error=True)
        callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user.EnumThreadWindows.argtypes = (wintypes.DWORD, callback, wintypes.LPARAM)
        user.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        user.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        windows = []

        @callback
        def find_window(handle, _):
            name = ctypes.create_unicode_buffer(128)
            user.GetClassNameW(handle, name, len(name))
            if name.value == "AIUsageHubTrayWindow":
                windows.append(handle)
            return True

        # Enumerate only this test thread. Never post to an installed app.
        toggled = threading.Event()

        class Panel:
            enabled = False

            def set_enabled(self, value):
                if value:
                    toggled.set()

        worker = tray.start_windows_tray(opened.set, report.set, quit_app.set, panel=Panel(), get_update=lambda: {})
        deadline = time.monotonic() + 5
        while worker.is_alive() and not windows and time.monotonic() < deadline:
            user.EnumThreadWindows(worker.native_id, find_window, 0)
            if not windows:
                time.sleep(.02)
        self.assertTrue(windows, "Tray window did not start")
        hwnd = windows[0]
        try:
            self.assertTrue(user.PostMessageW(hwnd, tray.WM_TRAYICON, 1, tray.WM_LBUTTONUP))
            self.assertTrue(opened.wait(3))
            self.assertTrue(user.PostMessageW(hwnd, tray.WM_COMMAND, tray.CMD_REPORT, 0))
            self.assertTrue(report.wait(3))
            self.assertTrue(user.PostMessageW(hwnd, tray.WM_COMMAND, tray.CMD_WIDGET, 0))
            self.assertTrue(toggled.wait(3))
            opened.clear()
            self.assertTrue(user.PostMessageW(hwnd, tray.WM_TRAYICON, 1, tray.NIN_BALLOONUSERCLICK))
            self.assertTrue(opened.wait(3))
        finally:
            user.PostMessageW(hwnd, tray.WM_COMMAND, tray.CMD_QUIT, 0)
            worker.join(3)
        self.assertTrue(quit_app.wait(3))
        self.assertFalse(worker.is_alive())


if __name__ == "__main__":
    unittest.main()

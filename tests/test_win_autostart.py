"""Windows login settings. All files, including real .lnk fixtures, live under a temporary root."""
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import desktop_app as desktop


class LoginShortcutTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory())) / "用户 & Work 🪐"
        self.program = root / "program"
        self.program.mkdir(parents=True)
        self.script = self.program / "desktop_app.py"
        self.script.touch()
        self.link = root / "Startup" / desktop.WIN_STARTUP_LINK.name
        self.legacy = self.link.with_name("AIUsageHub.vbs")
        stack.enter_context(patch.multiple(desktop, IS_WINDOWS=True, PROGRAM=self.program,
                                           WIN_STARTUP_VBS=self.legacy, WIN_STARTUP_LINK=self.link))
        stack.callback(desktop._checked_shortcut.cache_clear)

    def legacy_script(self):
        self.legacy.parent.mkdir(exist_ok=True)
        self.legacy.write_bytes(('Set WshShell = CreateObject("WScript.Shell")\r\r\n'
                                 f'WshShell.Run """C:\\Python\\pythonw.exe"" -B ""{self.script}"" --background", 0, False\r\r\n'
                                 ).encode("utf-8"))

    def test_enable_verify_cache_and_disable(self):
        def shell(args, **kwargs):
            self.assertEqual(args[1:3], ["-I", "-B"])
            self.assertEqual(Path(args[3]).name, "win_shortcut.py")
            self.assertEqual(args[-1], str(self.program))
            if args[4] == "create-startup":
                Path(args[5]).write_bytes(b"shortcut")
            else:
                self.assertEqual(args[4], "matches-startup")
            return subprocess.CompletedProcess(args, 0)

        with patch.object(desktop.subprocess, "run", side_effect=shell) as run:
            self.assertFalse(desktop.is_autostart_enabled())
            run.assert_not_called()
            desktop.set_windows_autostart(True)
            self.assertTrue(self.link.is_file())
            self.assertTrue(desktop.is_autostart_enabled())
            self.assertTrue(desktop.is_autostart_enabled())
            self.assertEqual(run.call_count, 2)
            desktop.set_windows_autostart(False)
            self.assertFalse(self.link.exists())
            self.assertFalse(desktop.is_autostart_enabled())

    def test_legacy_survives_failed_migration_and_can_be_disabled(self):
        self.legacy_script()
        with patch.object(desktop.subprocess, "run", side_effect=subprocess.TimeoutExpired("test", 8)):
            self.assertTrue(desktop.is_autostart_enabled())
            with self.assertRaises(OSError):
                desktop.set_windows_autostart(True)
            self.assertEqual(list(self.legacy.parent.iterdir()), [self.legacy])
            desktop.set_windows_autostart(False)
            self.assertFalse(self.legacy.exists())

    def test_preserve_unrelated_files_and_handle_shell_failure(self):
        self.link.parent.mkdir()
        self.link.write_bytes(b"unrelated")
        self.legacy.write_bytes(b"unrelated")
        with patch.object(desktop.subprocess, "run", return_value=subprocess.CompletedProcess([], 4)):
            self.assertFalse(desktop.is_autostart_enabled())
            with self.assertRaises(OSError):
                desktop.set_windows_autostart(True)
            desktop.set_windows_autostart(False)
        self.link.write_bytes(b"edited")
        with patch.object(desktop.subprocess, "run", side_effect=OSError("unavailable")) as run:
            self.assertFalse(desktop.is_autostart_enabled())
            self.assertFalse(desktop.is_autostart_enabled())
            self.assertEqual(run.call_count, 1)
            with self.assertRaises(OSError):
                desktop.set_windows_autostart(False)
        self.assertEqual(self.link.read_bytes(), b"edited")
        self.assertEqual(self.legacy.read_bytes(), b"unrelated")

    @unittest.skipUnless(os.name == "nt", "Windows shell COM interface")
    def test_temporary_windows_shortcut_round_trip(self):
        self.legacy_script()
        desktop.set_windows_autostart(True)
        self.assertFalse(self.legacy.exists())
        self.assertTrue(desktop.is_autostart_enabled())
        desktop.set_windows_autostart(False)
        self.assertFalse(desktop.is_autostart_enabled())
        self.assertFalse(self.link.exists())

    @unittest.skipUnless(os.name == "nt", "Windows shell COM interface")
    def test_desktop_shortcut_unicode_and_ownership(self):
        self.link.parent.mkdir()
        helper = [sys.executable, "-I", "-B", str(ROOT / "win_shortcut.py")]
        subprocess.run([*helper, "install", str(self.link), sys.executable, str(self.program)], check=True)
        for action, folder, expected in (("matches-old", self.program, 0),
                                         ("matches-old", self.program.parent, 4),
                                         ("matches-startup", self.program, 4)):
            result = subprocess.run([*helper, action, str(self.link), str(folder)])
            self.assertEqual(result.returncode, expected)
        desktop.set_windows_autostart(False)
        self.assertTrue(self.link.exists())

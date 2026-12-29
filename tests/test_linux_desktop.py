"""Linux desktop integration using simulated monitors and a disposable installation."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.request import Request

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import desktop_app as app
import linux_app as linux


class LinuxWindowTests(unittest.TestCase):
    def setUp(self):
        self.url = "http://127.0.0.1:4321/#key=fixture"
        for ctx in [patch.object(app, "IS_WINDOWS", False), patch.object(sys, "platform", "linux"),
                    patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-1"}, clear=True)]:
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_wayland_and_x11_logical_screen_sizes(self):
        with patch.object(linux, "app_browser", return_value="/usr/bin/chromium"), \
                patch.object(subprocess, "run") as probe, patch.object(subprocess, "Popen") as launch:
            launch.return_value.wait.side_effect = subprocess.TimeoutExpired("chromium", .25)
            for env, area, expected in [
                ({"WAYLAND_DISPLAY": "wayland-1"}, b"1440 960", ("488,800", "1160,800")),
                ({"DISPLAY": ":0"}, b"980 680", ("488,656", "956,656")),
                ({"DISPLAY": ":0"}, b"420 635", ("396,611", "396,611")),
                ({"DISPLAY": ":0"}, b"invalid", (None, None)),
            ]:
                with patch.dict(os.environ, env, clear=True):
                    probe.return_value.stdout = area
                    for explorer, size in enumerate(expected):
                        app.open_dashboard_url(self.url, explorer=bool(explorer))
                        command = ["/usr/bin/chromium", "--app=" + self.url]
                        if size:
                            command.append("--window-size=" + size)
                        self.assertEqual(launch.call_args.args[0], command)
                        self.assertTrue(launch.call_args.kwargs["start_new_session"])
                        self.assertEqual(probe.call_args.args[0][-1], "--work-area")

    def test_default_browser_and_launcher_fallback(self):
        paths = {k: os.path.abspath(k) for k in ["google-chrome", "xdg-open"]}
        with patch.object(linux.shutil, "which", side_effect=paths.get), \
                patch.object(subprocess, "run") as settings, patch.object(linux, "work_area", return_value=None), \
                patch.object(subprocess, "Popen") as launch:
            settings.return_value.stdout = b"google-chrome.desktop\n"
            self.assertEqual(linux.app_browser(), paths["google-chrome"])
            launch.return_value.wait.return_value = 1
            app.open_dashboard_url(self.url)
            self.assertEqual(launch.call_args_list[0].args[0][0], paths["google-chrome"])
            self.assertEqual(launch.call_args.args[0], [paths["xdg-open"], self.url])
            for browser in [b"firefox.desktop", b"other --option", b"org.chromium.Chromium.desktop"]:
                settings.return_value.stdout = browser
                launch.reset_mock()
                app.open_dashboard_url(self.url)
                self.assertEqual(launch.call_count, 1)
                self.assertEqual(launch.call_args.args[0], [paths["xdg-open"], self.url])
            settings.side_effect = subprocess.TimeoutExpired("xdg-settings", 1)
            self.assertIsNone(linux.app_browser())

    def test_browser_override_and_headless_mode(self):
        with patch.object(subprocess, "run") as settings, patch.object(subprocess, "Popen") as launch, \
                patch.object(app.webbrowser, "open", return_value=True) as browser:
            with patch.dict(os.environ, BROWSER="firefox"):
                app.open_dashboard_url(self.url)
            browser.assert_called_once_with(self.url)
            with patch.dict(os.environ, {}, clear=True), patch("builtins.print") as display:
                app.open_dashboard_url(self.url)
                self.assertIn(self.url, display.call_args.args[0])
            settings.assert_not_called()
            launch.assert_not_called()


@unittest.skipIf(os.name == "nt", "POSIX installer")
class LinuxInstallTests(unittest.TestCase):
    def test_install_switch_environment_and_upgrade(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            data = home / "Aster's $HOME 100% 中文"
            xdg = home / "xdg"
            env = {"HOME": str(home), "XDG_DATA_HOME": str(xdg), "XDG_CONFIG_HOME": str(home / "cfg"),
                   "AI_USAGE_HUB_OFFLINE": "1", "PYTHON": sys.executable, "PATH": os.environ["PATH"],
                   "CODEX_HOME": str(home / "empty-codex"), "PYTHONUTF8": "1"}

            def install():
                subprocess.run(["sh", str(ROOT / "scripts/linux/install.sh"), "--no-launch"],
                               cwd=home, env=dict(env, AI_USAGE_HUB_DATA_DIR=data.name),
                               check=True, stdout=subprocess.DEVNULL, timeout=30)
                self.assertFalse(list(data.glob(".stage.*")))

            install()
            start = data / "program/start"
            self.assertEqual(start.stat().st_mode & 0o777, 0o700)
            shortcut = xdg / "applications/io.github.ai-usage-hub.desktop"
            self.assertIn("Exec=" + app.desktop_quote(start), shortcut.read_text("utf8"))
            prefs = data / ".dashboard-preferences.json"
            prefs.write_text('{"lang":"zh"}')
            profiles = data / "Accounts/accounts.json"
            profiles.parent.mkdir(exist_ok=True)
            profiles.write_bytes(b'{"accounts":[]}')
            (start.parent / "obsolete.py").touch()
            install()
            self.assertFalse((start.parent / "obsolete.py").exists())
            self.assertEqual(profiles.read_bytes(), b'{"accounts":[]}')
            # A desktop session can lack both shell variables used by the installer.
            del env["XDG_DATA_HOME"]
            try:
                result = subprocess.run([str(start), "--url"], cwd=home, env=env, stdout=subprocess.PIPE,
                                        check=True, timeout=20)
                origin, key = result.stdout.decode().strip().split("/#key=")
                self.assertTrue((data / ".dashboard-session.json").is_file())
                request = Request(origin + "/api/preferences", headers={"Authorization": "Bearer " + key})
                with app.OPENER.open(request, timeout=3) as response:
                    self.assertEqual(json.load(response)["lang"], "zh")
            finally:
                subprocess.run([str(start), "--stop"], cwd=home, env=env, check=True, timeout=30)
            self.assertFalse((data / ".dashboard-session.json").exists())
            self.assertEqual(prefs.read_text(), '{"lang":"zh"}')
            self.assertEqual(profiles.read_bytes(), b'{"accounts":[]}')
            self.assertFalse((home / ".local/share/AIUsageHub").exists())

    def test_shortcut_failure_rolls_back_old_program(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder).resolve()
            program, stage = data / "program", data / ".stage.test"
            for path in [program, stage]:
                path.mkdir()
                (path / "start").write_text(path.name)
            with patch.multiple(app, DATA=data, PROGRAM=program, INSTANCE=data / ".lock"), \
                    patch.object(app, "shortcut", side_effect=OSError("no desktop folder")), \
                    self.assertRaises(OSError):
                app.install(stage)
            self.assertEqual((program / "start").read_text(), program.name)
            self.assertEqual((stage / "start").read_text(), stage.name)


if __name__ == "__main__":
    unittest.main()

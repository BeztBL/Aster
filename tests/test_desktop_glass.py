"""Exercise the Windows/Linux bridge over a real, ephemeral loopback port."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError
from urllib.parse import parse_qsl, urlsplit
from urllib.request import Request

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import desktop_app as desktop


class DesktopGlassTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        directory = stack.enter_context(tempfile.TemporaryDirectory())
        self.saved = Path(directory) / ".dashboard-preferences.json"
        stack.enter_context(patch.dict(os.environ, AI_USAGE_HUB_LAUNCH_AT_LOGIN="0"))
        stack.enter_context(patch.multiple(desktop, PREFERENCES=self.saved, is_autostart_enabled=lambda: True))
        self.server = stack.enter_context(desktop.Dashboard())
        self.base = "http://" + self.server.expected_host
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        stack.callback(thread.join, 2)
        stack.callback(self.server.shutdown)

    def request(self, path, post=None, *, auth=True, status=200, **headers):
        if auth:
            headers["Authorization"] = "Bearer " + self.server.token
        if post is not None and not isinstance(post, bytes):
            post = json.dumps(post).encode()
        req = Request(self.base + path, data=post, headers=headers)
        try:
            response = desktop.OPENER.open(req, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            self.assertEqual(response.code, status, path)
            return response.headers, response.read()

    def api(self, path, post=None):
        return json.loads(self.request("/api/" + path, post)[1])

    def test_public_asset_allowlist_and_preview_headers(self):
        for name, mime in [
            ("", "text/html"), ("dashboard.html", "text/html"), ("explorer.html", "text/html"),
            ("preferences.js", "text/javascript"), ("desktop_bridge.js", "text/javascript"),
            ("updates.js", "text/javascript"), ("cosmos.css", "text/css"), ("assets/alpine.jpg", "image/jpeg"),
            ("assets/orbit.jpg", "image/jpeg"), ("assets/frost.png", "image/png"),
        ]:
            with self.subTest(name=name):
                headers, body = self.request("/" + name, auth=False)
                self.assertEqual(headers.get_content_type(), mime)
                self.assertEqual(body, (ROOT / (name or "dashboard.html")).read_bytes())
                self.assertNotIn(self.server.token.encode(), body)
                preview = name == "dashboard.html"
                self.assertEqual(headers["X-Frame-Options"], "SAMEORIGIN" if preview else "DENY")
                directive = "frame-ancestors 'self'" if preview else "frame-ancestors 'none'"
                self.assertIn(directive, headers["Content-Security-Policy"])
        for path in ("/.dashboard-preferences.json", "/assets/../engine.py", "/assets/%2e%2e/engine.py"):
            self.request(path, status=404)
        self.request("/explorer.html", Host="example.invalid", status=403)

    def test_bridge_requires_key_and_same_origin(self):
        for path, body in (("/api/preferences", None), ("/api/preferences", {"lang": "en"}),
                           ("/api/explorer", b""), ("/api/open-explorer", {})):
            self.request(path, body, auth=False, status=403)
            self.request(path, body, Origin="https://example.invalid", status=403)
            self.request(path, body, Host="example.invalid", status=403)
        self.assertFalse(self.saved.exists())

    def test_release_and_widget_controls_require_authentication(self):
        self.server.panel = Mock(enabled=True)
        for route in ("release-update", "floating-window"):
            self.request("/api/" + route, b"true", auth=False, status=403)
            self.request("/api/" + route, {"bad": True}, status=400)
        self.request("/api/release-update", "https://other.invalid", status=400)
        self.request("/api/floating-window", 1, status=400)
        self.server.panel.set_enabled.assert_not_called()
        self.assertTrue(self.api("floating-window", True)["enabled"])
        self.server.panel.set_enabled.assert_called_once_with(True)
        with patch("release_updates.run", return_value={"enabled": False}) as update:
            self.assertFalse(self.api("release-update", "disable")["enabled"])
            update.assert_called_once_with("disable")

    def test_partial_preferences_and_detail_requests(self):
        self.assertEqual(self.api("preferences"), {"preferences": {}, "lang": ""})
        prefs = {"glass": 0, "showMix": False, "platforms": ["agy", "codex"], "totalFrom": "2024-02-29",
                 "fees": {"codex": 20, "agy": 19.99}, "overrides": {"2024-02": {"codex": 0}}}
        self.api("preferences", {"preferences": prefs})
        self.assertEqual(self.api("preferences"), {"preferences": prefs, "lang": ""})
        self.api("preferences", {"lang": "en"})
        self.api("preferences", {"preferences": {"overrides": {}, "showChart": True}})
        saved = {"lang": "en", "preferences": {**prefs, "overrides": {}, "showChart": True}}
        self.assertEqual(json.loads(self.saved.read_text(encoding="utf-8")), saved)
        self.assertEqual(self.api("preferences"), saved)
        with patch.object(desktop.engine, "compute_payload", return_value={}) as compute:
            usage = self.api("usage", b"")
            compute.assert_called_once_with(force_or_sync=False, include_explorer=False, total_from="2024-02-29")
            self.assertEqual(usage, {"launchAtLogin": True, "desktopPreferences": saved})
            compute.return_value = {"explorer": {"rows": []}}
            detail = self.api("explorer?sync=1", b"")
            compute.assert_called_with(force_or_sync=True, include_explorer=True, total_from="2024-02-29")
            self.assertEqual(detail, {**usage, "explorer": {"rows": []}})

    def test_invalid_preferences_do_not_replace_saved_file(self):
        self.api("preferences", {"lang": "zh"})
        before = self.saved.read_bytes()
        for data in ({"glass": 101}, {"glass": True}, {"showMix": 0}, {"platforms": [[]]},
                     {"platforms": ["other"]}, {"totalFrom": "2023-02-29"}, {"fees": {"codex": -1}},
                     {"overrides": {"2026-13": {}}}, {"fees": {"agy": float("nan")}}, {"unknown": 0}):
            self.request("/api/preferences", {"preferences": data}, status=400)
        for data in ({"lang": ""}, {"lang": "unknown"}, [], b"{", b"[" * 1200):
            self.request("/api/preferences", data, status=400)
        self.request("/api/preferences", {}, status=400, **{"Content-Length": str(desktop.MAX_PREFERENCES + 1)})
        self.assertEqual(self.saved.read_bytes(), before)
        self.saved.write_bytes(b"broken")
        self.assertEqual(self.api("preferences"), {"preferences": {}, "lang": ""})

    def test_windows_explorer_uses_private_fragment_and_larger_app_window(self):
        selection = {"scope": "codex", "account": "api:local:1a", "range": "all", "gran": "all_1d",
                     "view": "grid", "metric": "usd", "section": "settings"}
        with patch.multiple(desktop, IS_WINDOWS=True, find_windows_app_browser=lambda: "msedge.exe",
                            _windows_work_area=lambda: desktop._WorkArea(0, 0, 1920, 1040)), \
                patch.object(desktop.subprocess, "Popen") as spawn:
            self.assertEqual(self.api("open-explorer", selection), {"opened": True})
            args = spawn.call_args.args[0]
            self.assertEqual(args[0], "msedge.exe")
            self.assertEqual(args[2], "--window-size=1160,800")
            self.assertEqual(args[3], "--window-position=380,120")
            self.assertTrue(args[1].startswith("--app=" + self.base + "/explorer.html#"))
            url = urlsplit(args[1][len("--app="):])
            self.assertEqual(dict(parse_qsl(url.fragment)), {"key": self.server.token, **selection})
            self.assertFalse(url.query)
            for bad in ({"key": "other"}, {"section": "overview&key=other"}, {"scope": [1]}):
                self.request("/api/open-explorer", bad, status=400)
            self.assertEqual(spawn.call_count, 1)
            desktop.open_dashboard_url(self.base)
            self.assertIn("--window-size=512,820", spawn.call_args.args[0])


class WindowSizingTests(unittest.TestCase):
    def test_work_area_scales_and_restores_context_on_error(self):
        import ctypes
        user, shcore = Mock(), Mock()
        user.SetThreadDpiAwarenessContext.return_value = 0x100000001
        user.MonitorFromPoint.return_value = 0x100000002
        user.GetCursorPos.side_effect = lambda pt: setattr(pt._obj, "x", -1900) or 1

        def info(monitor, ptr):
            self.assertEqual(monitor, 0x100000002)
            work = ptr._obj.work
            # A display to the left of the primary, with a left-side taskbar.
            work.left, work.right, work.top, work.bottom = -1872, 0, 0, 1080
            return 1

        def dpi(monitor, kind, x, y):
            self.assertEqual((monitor, kind), (0x100000002, 0))
            x._obj.value = y._obj.value = 144
            return 0

        user.GetMonitorInfoW.side_effect = info
        shcore.GetDpiForMonitor.side_effect = dpi
        with patch.object(ctypes, "WinDLL", create=True, side_effect={"user32": user, "shcore": shcore}.get):
            self.assertEqual(desktop._windows_work_area(), desktop._WorkArea(-1872, 0, 1872, 1080, 144))
            self.assertEqual(user.MonitorFromPoint.call_args.args[0].x, -1900)
            user.GetCursorPos.side_effect = lambda pt: 0
            self.assertIsNotNone(desktop._windows_work_area())
            point = user.MonitorFromPoint.call_args.args[0]
            self.assertEqual((point.x, point.y), (0, 0))
            shcore.GetDpiForMonitor.side_effect = OSError()
            self.assertIsNone(desktop._windows_work_area())
        self.assertEqual(user.SetThreadDpiAwarenessContext.call_args_list,
                         [call(-3), call(0x100000001)] * 3)

    def test_window_size_on_small_work_areas_and_unknown_displays(self):
        url = "http://127.0.0.1:10000/"
        with patch.multiple(desktop, IS_WINDOWS=True, find_windows_app_browser=lambda: "chrome.exe"), \
                patch.object(desktop.subprocess, "Popen") as spawn:
            for area, normal, large in [
                (desktop._WorkArea(0, 0, 1366, 728, 120), ("512,558", "290,12"), ("1068,558", "12,12")),
                (desktop._WorkArea(0, 0, 400, 720), ("376,696", "12,12"), ("376,696", "12,12")),
                (None, ("512,820", None), ("1160,800", None)),
            ]:
                with patch.object(desktop, "_windows_work_area", return_value=area):
                    for explorer, (size, position) in [(False, normal), (True, large)]:
                        desktop.open_dashboard_url(url, explorer=explorer)
                        expected = ["chrome.exe", "--app=" + url, "--window-size=" + size]
                        if position:
                            expected.append("--window-position=" + position)
                        self.assertEqual(spawn.call_args.args[0], expected)

    def test_corrects_only_the_new_tagged_chromium_window(self):
        import ctypes
        user = Mock()
        marker = "0123456789abcdef"
        url = "http://127.0.0.1:10000/#key=private"
        area = desktop._WorkArea(-1872, 0, 1872, 1080, 144)
        old, fresh = 0x100000001, 0x100000002
        title = f"Aster [{marker}] - Microsoft Edge"
        titles = {old: title}

        def enumerate_windows(callback, arg):
            return all(callback(hwnd, arg) for hwnd in titles)

        def launched(*args, **kwargs):
            # Chrome may hand off to an existing process, and the application
            # title is only available once the page has loaded.
            titles.update({3: "Aster", 4: "Aster [0000000000000000]", 5: title, 6: title, fresh: "Loading"})

        user.EnumWindows.side_effect = enumerate_windows
        user.GetClassNameW.side_effect = lambda hwnd, buf, _: setattr(
            buf, "value", "OtherApp" if hwnd == 5 else "Chrome_WidgetWin_1") or 1
        user.GetWindowTextW.side_effect = lambda hwnd, buf, _: setattr(buf, "value", titles[hwnd]) or 1
        # A hidden, maximized Edge window already has a title on startup.
        user.IsWindowVisible.return_value = False
        user.IsZoomed.return_value = True
        user.IsIconic.side_effect = lambda hwnd: hwnd == 6
        user.SetThreadDpiAwarenessContext.return_value = 0x100000003
        with patch.multiple(desktop, IS_WINDOWS=True, find_windows_app_browser=lambda: "msedge.exe",
                            _windows_work_area=lambda: area), \
                patch.object(ctypes, "WinDLL", create=True, return_value=user), \
                patch.object(ctypes, "WINFUNCTYPE", create=True, return_value=lambda f: f), \
                patch.object(desktop.secrets, "token_hex", return_value=marker), \
                patch.object(desktop.subprocess, "Popen", side_effect=launched) as spawn, \
                patch.object(desktop.time, "monotonic", side_effect=[0, 0.01, 0.11, 6]), \
                patch.object(desktop.time, "sleep", side_effect=lambda _: titles.update({fresh: title})):
            desktop.open_dashboard_url(url)
        self.assertEqual(spawn.call_args.args[0], ["msedge.exe", "--app=" + url + "&asterWindow=" + marker,
                                                 "--window-size=512,696", "--window-position=-880,12"])
        user.ShowWindowAsync.assert_called_once_with(fresh, 4)
        user.SetWindowPos.assert_called_once_with(fresh, None, -1320, 18, 768, 1044, 0x4014)
        self.assertEqual(user.SetThreadDpiAwarenessContext.call_args_list, [call(-3), call(0x100000003)])

    def test_native_positioning_failure_never_opens_a_second_browser(self):
        url = "http://127.0.0.1:10000/#key=private"
        with patch.multiple(desktop, IS_WINDOWS=True, find_windows_app_browser=lambda: "msedge.exe",
                            _windows_work_area=lambda: desktop._WorkArea(0, 0, 1920, 1080)), \
                patch.object(desktop, "_windows_app_placement", return_value=Mock(side_effect=OSError())), \
                patch.object(desktop.subprocess, "Popen") as spawn, \
                patch.object(desktop.webbrowser, "open") as fallback:
            desktop.open_dashboard_url(url)
            spawn.assert_called_once()
            fallback.assert_not_called()

    def test_unreadable_browser_path_and_failed_launch_fall_back(self):
        paths = [str(ROOT / "locked"), str(ROOT / "browser")]
        browser = os.path.join(paths[1], "msedge.exe")

        def readable(file):
            self.assertTrue(os.path.isabs(file))
            if file.startswith(paths[0]):
                raise PermissionError("locked drive")
            return file == browser

        with patch.dict(os.environ, {"ProgramFiles": "", "ProgramFiles(x86)": "", "LOCALAPPDATA": ""}), \
                patch.object(os, "get_exec_path", return_value=[".", *paths]), \
                patch.object(os.path, "isfile", side_effect=readable):
            self.assertEqual(desktop.find_windows_app_browser(), browser)

        with patch.multiple(desktop, IS_WINDOWS=True, find_windows_app_browser=lambda: browser,
                            _windows_work_area=lambda: None), \
                patch.object(desktop.subprocess, "Popen", side_effect=PermissionError()), \
                patch.object(desktop.webbrowser, "open", return_value=True) as fallback:
            desktop.open_dashboard_url("http://127.0.0.1:10000/")
            fallback.assert_called_once_with("http://127.0.0.1:10000/")


if __name__ == "__main__":
    unittest.main()

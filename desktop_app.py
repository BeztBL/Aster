"""Cross-platform Windows & Linux desktop launcher, system tray host, and loopback dashboard."""
import argparse
from datetime import date
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import NamedTuple
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener
import webbrowser

from compat import atomic_write_text as atomic_text, file_lock as lock

# Keep one data directory when started from Explorer or from the packaged
# Codex session that originally installed this Windows copy of Aster.
SOURCE = Path(__file__).resolve().parent
if os.name == "nt" and SOURCE.name == "program" and SOURCE.parent.name == "AIUsageHub":
    os.environ.setdefault("AI_USAGE_HUB_DATA_DIR", str(SOURCE.parent))

import engine
from desktop_accounts import AccountError
from desktop_codex import AccountService
from win_tray import start_windows_tray

IS_WINDOWS = os.name == "nt"
DATA = Path(engine.BASE_DIR)
PROGRAM = DATA / "program"
STATE = DATA / ".dashboard-session.json"
INSTANCE = DATA / ".dashboard.lock"
WIN_STARTUP_VBS = (
    Path(os.environ.get("APPDATA") or (Path.home() / "AppData/Roaming"))
    / "Microsoft/Windows/Start Menu/Programs/Startup/AIUsageHub.vbs"
)
WIN_STARTUP_LINK = WIN_STARTUP_VBS.with_name("Aster - AI Usage Hub.lnk")
AUTOSTART = (Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") /
             "autostart/io.github.ai-usage-hub.desktop")
SHORTCUT = (Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") /
            "applications/io.github.ai-usage-hub.desktop")
OPENER = build_opener(ProxyHandler({}))
MAX_UPLOAD = 100 * 1024 * 1024
MAX_LOG_BYTES = 1024 * 1024
MAX_PREFERENCES = 64 * 1024
PREFERENCES = DATA / ".dashboard-preferences.json"
MODULES = {"showPayback", "showMix", "showRecent", "showSource", "showChart"}
SELECTION = {"scope", "account", "range", "gran", "metric", "view", "section", "lang"}
# Only these shipped, public resources may be loaded without a session key.
STATIC = {
    "/": ("dashboard.html", "text/html; charset=utf-8"),
    "/dashboard.html": ("dashboard.html", "text/html; charset=utf-8"),
    "/explorer.html": ("explorer.html", "text/html; charset=utf-8"),
    "/accounts.js": ("accounts.js", "text/javascript; charset=utf-8"),
    "/desktop_accounts.js": ("desktop_accounts.js", "text/javascript; charset=utf-8"),
    "/desktop_accounts.css": ("desktop_accounts.css", "text/css; charset=utf-8"),
    "/updates.js": ("updates.js", "text/javascript; charset=utf-8"),
    "/preferences.js": ("preferences.js", "text/javascript; charset=utf-8"),
    "/desktop_bridge.js": ("desktop_bridge.js", "text/javascript; charset=utf-8"),
    "/cosmos.css": ("cosmos.css", "text/css; charset=utf-8"),
    "/assets/orbit.jpg": ("assets/orbit.jpg", "image/jpeg"),
    "/assets/alpine.jpg": ("assets/alpine.jpg", "image/jpeg"),
    "/assets/frost.png": ("assets/frost.png", "image/png"),
}


def valid_fees(fees):
    return isinstance(fees, dict) and all(
        app in engine.APP_LABELS and type(fee) in (int, float) and 0 <= fee <= 999999.99
        for app, fee in fees.items()
    )


def validate_preferences(settings):
    """Keep the desktop file limited to fields consumed by preferences.js."""
    if (not isinstance(settings, dict) or set(settings) - {"lang", "preferences"}
            or ("lang" in settings and settings["lang"] not in ("zh", "en"))):
        raise ValueError("Invalid dashboard settings.")
    prefs = settings.get("preferences", {})
    if not isinstance(prefs, dict) or set(prefs) - MODULES - {"glass", "platforms", "fees", "overrides", "totalFrom"}:
        raise ValueError("Invalid dashboard preferences.")
    if any(not isinstance(prefs[k], bool) for k in MODULES.intersection(prefs)):
        raise ValueError("Invalid module toggle.")
    if "glass" in prefs and (type(prefs["glass"]) is not int or not 0 <= prefs["glass"] <= 100):
        raise ValueError("Invalid glass level.")
    if "platforms" in prefs:
        apps = prefs["platforms"]
        if (not isinstance(apps, list) or not apps
                or any(not isinstance(k, str) or k not in engine.APP_LABELS for k in apps)
                or len(apps) != len(set(apps))):
            raise ValueError("Invalid platform selection.")
    start = prefs.get("totalFrom", "")
    if start != "" and (not isinstance(start, str) or not start or start[0] == "0"
                        or date.fromisoformat(start).isoformat() != start):
        raise ValueError("Invalid start date.")
    months = prefs.get("overrides", {})
    if (not valid_fees(prefs.get("fees", {})) or not isinstance(months, dict)
            or any(not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", k) or not valid_fees(v)
                   for k, v in months.items())):
        raise ValueError("Invalid subscription fees.")


def read_preferences():
    # Leave the choice to the browser's locale until the first language change.
    defaults = {"preferences": {}, "lang": ""}
    try:
        with PREFERENCES.open("rb") as f:
            raw = f.read(MAX_PREFERENCES + 1)
        if len(raw) <= MAX_PREFERENCES:
            saved = json.loads(raw)
            validate_preferences(saved)
            return {**defaults, **saved}
    except (OSError, ValueError, RecursionError):
        pass
    return defaults


def icon_path():
    candidate = SOURCE / "assets" / "app.png"
    return candidate if candidate.is_file() else SOURCE / "app.png"


def pythonw_executable():
    if IS_WINDOWS:
        pw = Path(sys.executable).with_name("pythonw.exe")
        if pw.is_file():
            return str(pw)
    return sys.executable


def _startup_script():
    installed = PROGRAM / "desktop_app.py"
    return installed if installed.is_file() else Path(__file__).resolve()


def _legacy_startup_owned(script):
    """Recognize only our previous login script, without executing it."""
    if not WIN_STARTUP_VBS.is_file() or WIN_STARTUP_VBS.is_symlink():
        return False
    with WIN_STARTUP_VBS.open("rb") as stream:
        text = stream.read(8193)
    if len(text) > 8192:
        return False
    lines = list(filter(None, text.decode("utf-8-sig", "replace").splitlines()))
    return (len(lines) == 2 and lines[0] == 'Set WshShell = CreateObject("WScript.Shell")'
            and re.fullmatch(r'WshShell\.Run """[^"]+"" -B ""' + re.escape(str(script))
                             + r'"" --background", 0, False', lines[1], re.I) is not None)


def _windows_shortcut(link, script, *, create=False):
    # As in the installer, use the built-in shell COM interface. Paths travel
    # as Unicode data, never as a command or as an ANSI-encoded .vbs file.
    command = r"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
if ($env:ASTER_CREATE -eq '1') {
    $sc = $shell.CreateShortcut($env:ASTER_LINK)
    $sc.TargetPath = $env:ASTER_PYTHON
    $sc.Arguments = $env:ASTER_ARGS
    $sc.WorkingDirectory = $env:ASTER_DIR
    $icon = Join-Path $env:ASTER_DIR 'assets\app.ico'
    if (Test-Path -LiteralPath $icon) { $sc.IconLocation = $icon + ',0' }
    $sc.Description = 'Aster - Background startup'
    $sc.Save()
}
$sc = $shell.CreateShortcut($env:ASTER_LINK)
if ($sc.Description -ne 'Aster - Background startup' -or $sc.Arguments -ne $env:ASTER_ARGS) { exit 4 }
if ($env:ASTER_CREATE -eq '1' -and $sc.TargetPath -ne $env:ASTER_PYTHON) { exit 5 }
"""
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    env = dict(os.environ, ASTER_CREATE="1" if create else "0", ASTER_LINK=str(link),
               ASTER_PYTHON=pythonw_executable(), ASTER_DIR=str(script.parent),
               ASTER_ARGS=f'-B "{script}" --background')
    try:
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", command],
                                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                timeout=8)
    except subprocess.TimeoutExpired as exc:
        raise OSError("Windows login shortcut timed out.") from exc
    if result.returncode == 4 and not create:
        return False
    if result.returncode:
        raise OSError("Cannot access the Windows login shortcut.")
    return True


@lru_cache(maxsize=2)
def _checked_shortcut(link, script, signature):
    # The dashboard polls frequently. Recheck ownership only on disk changes.
    try:
        return _windows_shortcut(link, script)
    except OSError:
        # Avoid relaunching a blocked shell on every usage poll. Explicit
        # changes always bypass the cache and report errors to the caller.
        return False


def is_autostart_enabled():
    if not IS_WINDOWS:
        return AUTOSTART.is_file()
    script = _startup_script()
    try:
        if _legacy_startup_owned(script):
            return True
        if WIN_STARTUP_LINK.is_file() and not WIN_STARTUP_LINK.is_symlink():
            info = WIN_STARTUP_LINK.stat()
            return _checked_shortcut(WIN_STARTUP_LINK, script, (info.st_ino, info.st_mtime_ns, info.st_size))
    except OSError:
        pass  # A restricted Startup folder must not break dashboard refreshes.
    return False


def set_windows_autostart(enabled):
    link, script = WIN_STARTUP_LINK, _startup_script()
    owned = link.is_file() and not link.is_symlink() and _windows_shortcut(link, script)
    if enabled:
        if not owned and (link.exists() or link.is_symlink()):
            raise OSError("This Windows login shortcut belongs to another application.")
        link.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=link.parent) as stage:
            staged = Path(stage) / link.name
            _windows_shortcut(staged, script, create=True)
            if owned:
                staged.replace(link)
            else:
                staged.rename(link)  # On Windows, never replaces an existing file.
    elif owned:
        link.unlink()
    _checked_shortcut.cache_clear()
    if _legacy_startup_owned(script):
        WIN_STARTUP_VBS.unlink()


def desktop_quote(path):
    if "\n" in str(path) or "\r" in str(path):
        raise ValueError("Unsupported newline in install path")
    escaped = str(path).replace("%", "%%").replace("\\", "\\\\\\\\")
    for char in ('"', "$", "`"):
        escaped = escaped.replace(char, "\\\\" + char)
    return '"' + escaped + '"'


def shortcut(path, background=False):
    command = desktop_quote(PROGRAM / "start") + (" --background" if background else "")
    icon = str(PROGRAM / "app.png").replace("\\", "\\\\")
    atomic_text(path, "\n".join([
        "[Desktop Entry]", "Type=Application", "Name=Aster - AI Usage Hub",
        "Comment=Local AI usage dashboard and Codex account manager", f"Exec={command}", f"Icon={icon}",
        "Terminal=false", "Categories=Development;Utility;", "",
    ]), 0o644)


def state():
    try:
        saved = json.loads(STATE.read_text(encoding="utf-8"))
        port, token = saved["port"], saved["token"]
        if type(port) is int and 0 < port <= 65535 and isinstance(token, str) and len(token) == 43:
            return f"http://127.0.0.1:{port}", token
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def send(endpoint, route, method="GET", timeout=2):
    url, token = endpoint
    request = Request(url + route, method=method, headers={"Authorization": "Bearer " + token})
    with OPENER.open(request, timeout=timeout) as response:
        return response.read()


def stop():
    for _ in range(150):
        try:
            with lock(INSTANCE, wait=False):
                return
        except BlockingIOError:
            running = state()
            if running:
                try:
                    send(running, "/api/quit", "POST", timeout=0.2)
                except (URLError, TimeoutError, OSError):
                    pass
            time.sleep(0.2)
    raise RuntimeError("The old AI Usage Hub is still running. Close it and retry the upgrade.")


class Dashboard(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.token = secrets.token_urlsafe(32)
        self.expected_host = "127.0.0.1:" + str(self.server_port)
        self.engine_lock = threading.Lock()
        self.stopping = threading.Event()
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
        self.panel = None
        self.update_info = None
        self.update_lock = threading.Lock()
        self.accounts = AccountService(DATA, home)
        if IS_WINDOWS:
            from win_codex_restart import available, apply_with_restart
            if available(home):
                self.accounts.store.apply_with_restart = apply_with_restart

    def check_update(self, action):
        import release_updates
        with self.update_lock:
            self.update_info = release_updates.run(action)
            return self.update_info

    def monitor_updates(self):
        # Network access runs outside both the usage and the quota queues.
        while not self.stopping.is_set():
            try:
                self.check_update("poll")
            except (ValueError, OSError):
                pass
            self.stopping.wait(1800)

    def server_close(self):
        self.stopping.set()
        if self.panel:
            self.panel.close()
        if hasattr(self, "accounts"):
            self.accounts.close()
        super().server_close()

    def quit(self):
        if not self.stopping.is_set():
            self.stopping.set()
            threading.Thread(target=self.finish, daemon=True).start()

    def finish(self):
        with self.engine_lock:
            self.shutdown()


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, *_):
        pass

    def reply(self, status, body=b"", content="text/plain; charset=utf-8", *, preview=False):
        self.send_response(status)
        self.send_header("Content-Type", content)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN" if preview else "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        ancestors = "'self'" if preview else "'none'"
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                         f"frame-ancestors {ancestors}; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)
        if status >= 400 and self.command == "POST" and self.close_connection:
            self._discard_rejected_body()

    def _discard_rejected_body(self):
        # Closing with unread POST bytes can reset a Windows loopback socket
        # before the browser receives the error. Never parse a rejected body.
        if getattr(self, "_body_started", False) or "Transfer-Encoding" in self.headers:
            return
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,5}", lengths[0]):
            return
        remaining = int(lengths[0])
        if remaining > 65536:
            return
        deadline = time.monotonic() + 0.2
        try:
            while remaining:
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    break
                self.connection.settimeout(timeout)
                chunk = self.rfile.read1(remaining)
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            pass  # The client has already gone away or stopped sending.

    def json(self, value):
        self.reply(200, json.dumps(value, ensure_ascii=False, allow_nan=False).encode(), "application/json; charset=utf-8")

    def valid_host(self):
        valid = self.headers.get("Host") == self.server.expected_host
        if not valid:
            self.reply(403, b"Invalid host.")
        return valid

    def authorized(self):
        origin = self.headers.get("Origin")
        same_site = origin in (None, "http://" + self.server.expected_host)
        supplied = (self.headers.get("Authorization") or "").encode("utf-8")
        expected = ("Bearer " + self.server.token).encode()
        if same_site and secrets.compare_digest(supplied, expected):
            return True
        self.reply(403, b"Open Aster from its application shortcut to unlock this tab.")
        return False

    def do_GET(self):
        if not self.valid_host():
            return
        route = urlsplit(self.path).path
        if route in STATIC:
            name, mime = STATIC[route]
            try:
                content = (SOURCE / name).read_bytes()
            except OSError:
                return self.reply(404, b"Missing dashboard resource.")
            return self.reply(200, content, mime, preview=route == "/dashboard.html")
        if route == "/favicon.ico":
            ico = icon_path()
            return self.reply(200, ico.read_bytes() if ico.is_file() else b"", "image/png")
        if not self.authorized():
            return
        if route == "/api/health":
            return self.reply(200, b"ok")
        if route == "/api/preferences":
            return self.use_engine(lambda: self.json(read_preferences()))
        if route == "/api/pricing":
            return self.reply(200, Path(engine.PRICING_PATH).read_bytes(), "application/json")
        if route == "/api/report":
            return self.use_engine(lambda: self.reply(
                200, Path(engine.write_html_report(
                    engine.compute_payload(include_xai_events=True, include_conversations=True)
                )).read_bytes(),
                "text/html; charset=utf-8"))
        self.reply(404, b"Unknown route.")

    def do_POST(self):
        if not self.valid_host() or not self.authorized():
            return
        route = urlsplit(self.path)
        if route.path == "/api/quit":
            self.reply(200, b"ok")
            return self.server.quit()
        if route.path in ("/api/usage", "/api/explorer"):
            return self.use_engine(lambda: self.usage(force=route.query == "sync=1",
                                                      explorer=route.path == "/api/explorer"))
        if route.path == "/api/accounts":
            # This endpoint can handle a new API key. Only the authenticated
            # dashboard itself can submit a JSON request, never a form or URL.
            if (route.query or self.headers.get("Origin") != "http://" + self.server.expected_host
                    or self.headers.get_content_type() != "application/json"):
                return self.reply(403, b"invalid_request")
            return self.account_request()
        if route.path == "/api/preferences":
            return self.use_engine(self.save_preferences)
        if route.path == "/api/open-explorer":
            return self.use_engine(self.open_explorer)
        if route.path == "/api/import":
            return self.use_engine(self.import_file)
        if route.path == "/api/release-update":
            try:
                action = self.json_body(64)
                if action not in ("check", "enable", "disable", "dismiss"):
                    return self.reply(400, b"invalid_request")
                return self.json(self.server.check_update(action))
            except (ValueError, OSError):
                return self.reply(400, b"unavailable")
        if route.path == "/api/floating-window" and self.server.panel:
            return self.use_engine(self.floating_window)
        if route.path == "/api/autostart":
            return self.use_engine(self.autostart)
        self.reply(404, b"Unknown route.")

    def account_request(self):
        try:
            request = self.json_body(32 * 1024)
        except (ValueError, TypeError, OSError):
            return self.reply(400, b"invalid_request")
        try:
            self.json(self.server.accounts.handle(request))
        except AccountError as error:
            code = str(error)
            # Never include an exception message, file path, or CLI output.
            if code not in {"invalid_url", "invalid_key", "invalid_model", "invalid_name",
                            "key_required", "no_login", "unsupported", "active", "missing",
                            "conflict", "confirmation", "storage", "invalid_request", "python_required",
                            "cli_missing", "login_failed", "login_required", "quota_unavailable", "busy",
                            "desktop_unavailable", "desktop_busy", "desktop_recovery"}:
                code = "storage"
            return self.reply(400, code.encode("ascii"))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            return self.reply(500, b"storage")

    def usage(self, force, explorer):
        settings = read_preferences()
        payload = engine.compute_payload(force_or_sync=force, include_explorer=explorer,
                                         total_from=settings["preferences"].get("totalFrom", ""))
        payload["launchAtLogin"] = is_autostart_enabled()
        payload["desktopPreferences"] = settings
        if self.server.panel:
            self.server.panel.observe(payload)
            payload["floatingWindow"] = self.server.panel.enabled
        if self.server.update_info is not None:
            payload["releaseUpdate"] = self.server.update_info
        self.json(payload)

    def json_body(self, limit):
        raw = bytearray()
        self.body(limit, raw.extend)
        try:
            return json.loads(raw)
        except RecursionError as exc:
            raise ValueError("Invalid JSON.") from exc

    def save_preferences(self):
        update = self.json_body(MAX_PREFERENCES)
        validate_preferences(update)
        settings = read_preferences()
        if "lang" in update:
            settings["lang"] = update["lang"]
        # Fee overrides are replaced as a whole so a deleted month stays deleted.
        settings["preferences"].update(update.get("preferences", {}))
        stored = settings if settings["lang"] else {"preferences": settings["preferences"]}
        content = json.dumps(stored, separators=(",", ":"), allow_nan=False)
        if len(content) > MAX_PREFERENCES:
            raise ValueError("Too many settings.")
        atomic_text(PREFERENCES, content)
        self.json(settings)

    def open_explorer(self):
        selection = self.json_body(2048)
        if (not isinstance(selection, dict) or set(selection) - SELECTION or
                any(not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9:_-]{1,128}", v)
                    for v in selection.values() if v is not None)):
            raise ValueError("Invalid dashboard selection.")
        fragment = urlencode({"key": self.server.token, **{k: v for k, v in selection.items() if v is not None}})
        url = f"http://{self.server.expected_host}/explorer.html#{fragment}"
        open_dashboard_url(url, explorer=True)
        self.json({"opened": True})

    def use_engine(self, task):
        with self.server.engine_lock:
            if self.server.stopping.is_set():
                return self.reply(503, b"AI Usage Hub is closing.")
            try:
                os.environ["AI_USAGE_HUB_LAUNCH_AT_LOGIN"] = "1" if is_autostart_enabled() else "0"
                task()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (OSError, ValueError, engine.csv.Error, engine.sqlite3.Error) as error:
                self.reply(400, str(error).encode("utf-8", errors="replace"))

    def body(self, limit, consume):
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= limit:
            raise ValueError("Invalid request size.")
        self._body_started = True
        while length:
            chunk = self.rfile.read(min(length, 65536))
            if not chunk:
                raise ValueError("The upload stopped early.")
            consume(chunk)
            length -= len(chunk)

    def import_file(self):
        staged = None
        try:
            with tempfile.NamedTemporaryFile(dir=DATA, suffix=".csv", delete=False) as upload:
                staged = Path(upload.name)
                self.body(MAX_UPLOAD, upload.write)
                upload.flush()
            self.json(engine.import_xai_csv(str(staged)))
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)

    def floating_window(self):
        enabled = self.json_body(10)
        if type(enabled) is not bool:
            raise ValueError("Invalid floating window setting.")
        self.server.panel.set_enabled(enabled)
        self.json({"enabled": self.server.panel.enabled})

    def autostart(self):
        value = bytearray()
        self.body(10, value.extend)
        enabled = json.loads(value)
        if not isinstance(enabled, bool):
            raise ValueError("Invalid preference.")
        if IS_WINDOWS:
            set_windows_autostart(enabled)
        elif enabled:
            shortcut(AUTOSTART, background=True)
        else:
            AUTOSTART.unlink(missing_ok=True)
        self.json({"enabled": enabled})


def find_windows_app_browser():
    # Check known install folders first. Never resolve an executable against
    # the current directory or let an offline PATH drive hide a later match.
    roots = ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
    for vendor, product, exe in (("Microsoft", "Edge", "msedge.exe"), ("Google", "Chrome", "chrome.exe")):
        candidates = [os.path.join(os.environ.get(k, ""), vendor, product, "Application", exe) for k in roots]
        candidates.extend(os.path.join(path.strip('"'), exe) for path in os.get_exec_path() if path)
        for path in candidates:
            try:
                if os.path.isabs(path) and os.path.isfile(path):
                    return path
            except OSError:
                continue
    return None


class _WorkArea(NamedTuple):
    # Win32 uses physical screen coordinates, GDK already uses logical ones.
    x: int
    y: int
    width: int
    height: int
    dpi: int = 96

    def centered(self, width, height):
        w, h = round(width * self.dpi / 96), round(height * self.dpi / 96)
        return self.x + (self.width - w) // 2, self.y + (self.height - h) // 2, w, h


def _windows_work_area(point=None):
    """Return the work area containing a saved widget position or the pointer."""
    import ctypes as ct
    from ctypes import wintypes as wt

    class MonitorInfo(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("monitor", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]

    try:
        user = ct.WinDLL("user32")
        dpi_for_monitor = ct.WinDLL("shcore").GetDpiForMonitor
        dpi_for_monitor.argtypes = (wt.HANDLE, ct.c_int, ct.POINTER(wt.UINT), ct.POINTER(wt.UINT))
        user.MonitorFromPoint.argtypes = (wt.POINT, wt.DWORD)
        user.MonitorFromPoint.restype = wt.HANDLE
        user.GetMonitorInfoW.argtypes = (wt.HANDLE, ct.POINTER(MonitorInfo))
        user.SetThreadDpiAwarenessContext.argtypes = (wt.HANDLE,)
        user.SetThreadDpiAwarenessContext.restype = wt.HANDLE
        # Query physical work bounds without changing DPI handling on the tray
        # or server threads. Chromium's window-size switch expects DIPs.
        previous = user.SetThreadDpiAwarenessContext(-3)  # PER_MONITOR_AWARE
        if not previous:
            return None
        try:
            pt = wt.POINT(*point) if point is not None else wt.POINT()
            # Some launches have no pointer access yet. In that case use
            # the primary monitor at (0, 0), including taskbar and DPI.
            if point is None and not user.GetCursorPos(ct.byref(pt)):
                pt = wt.POINT(0, 0)
            monitor = user.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
            info = MonitorInfo(ct.sizeof(MonitorInfo))
            dx, dy = wt.UINT(), wt.UINT()
            if not monitor or not user.GetMonitorInfoW(monitor, ct.byref(info)):
                return None
            if dpi_for_monitor(monitor, 0, ct.byref(dx), ct.byref(dy)) != 0 or not dx.value or not dy.value:
                return None
            rect = info.work  # excludes the taskbar on any edge
            if min(rect.right - rect.left, rect.bottom - rect.top) * 96 // dx.value <= 24:
                return None
            return _WorkArea(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top, dx.value)
        finally:
            user.SetThreadDpiAwarenessContext(previous)
    except (AttributeError, OSError):
        # Older Windows builds and noninteractive sessions can lack these APIs.
        return None


def _windows_app_placement(marker, bounds):
    """Snapshot before launch. A running browser may ignore both geometry flags."""
    import ctypes as ct
    from ctypes import wintypes as wt

    user = ct.WinDLL("user32")
    callback = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    user.EnumWindows.argtypes = (callback, wt.LPARAM)
    user.SetThreadDpiAwarenessContext.argtypes = (wt.HANDLE,)
    user.SetThreadDpiAwarenessContext.restype = wt.HANDLE
    user.GetClassNameW.argtypes = user.GetWindowTextW.argtypes = (wt.HWND, wt.LPWSTR, ct.c_int)
    user.IsZoomed.argtypes = user.IsIconic.argtypes = (wt.HWND,)
    user.ShowWindowAsync.argtypes = (wt.HWND, ct.c_int)
    user.SetWindowPos.argtypes = (wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT)

    def windows():
        handles = set()

        @callback
        def collect(hwnd, _):
            handles.add(hwnd)
            return True

        if not user.EnumWindows(collect, 0):
            raise OSError("Cannot enumerate desktop windows")
        return handles

    existing = windows()

    def place():
        # Never target a pre-existing browser, even if it opened the URL in a
        # new tab. The one-use title distinguishes concurrent app launches.
        text = ct.create_unicode_buffer(512)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            for hwnd in windows() - existing:
                # Edge may already have the title while still hidden. Apply
                # geometry before the first show, but respect a minimize.
                if user.IsIconic(hwnd):
                    continue
                if not user.GetClassNameW(hwnd, text, len(text)) or text.value != "Chrome_WidgetWin_1":
                    continue
                if not user.GetWindowTextW(hwnd, text, len(text)) or f"Aster [{marker}]" not in text.value:
                    continue
                previous = user.SetThreadDpiAwarenessContext(-3)
                if not previous:
                    return
                try:
                    if user.IsZoomed(hwnd):
                        user.ShowWindowAsync(hwnd, 4)  # SW_SHOWNOACTIVATE
                    # SWP_ASYNCWINDOWPOS | SWP_NOACTIVATE | SWP_NOZORDER
                    user.SetWindowPos(hwnd, None, *bounds, 0x4014)
                finally:
                    user.SetThreadDpiAwarenessContext(previous)
                return  # Subsequent resizes belong to the user.
            time.sleep(0.1)

    return place


def _open_app_window(browser, url, area, explorer):
    width, height = (1160, 800) if explorer else (512, 820)
    if area:
        width = min(width, area.width * 96 // area.dpi - 24)
        height = min(height, area.height * 96 // area.dpi - 24)
    marker = None
    if not explorer and urlsplit(url).fragment.startswith("key="):
        marker = secrets.token_hex(8)  # Independent of the private session key.
        url += "&asterWindow=" + marker
    args = [browser, f"--app={url}", f"--window-size={width},{height}"]
    place = None
    if area and (IS_WINDOWS or not os.environ.get("WAYLAND_DISPLAY")):
        bounds = area.centered(width, height)
        args.append(f"--window-position={bounds[0] * 96 // area.dpi},{bounds[1] * 96 // area.dpi}")
        if IS_WINDOWS and marker:
            try:
                place = _windows_app_placement(marker, bounds)
            except (AttributeError, OSError):
                pass  # Keep the browser hints if Win32 placement isn't available.
    options = ({"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
               if IS_WINDOWS else {"start_new_session": True})
    try:
        child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, **options)
        if not IS_WINDOWS:
            # A native launcher can exit immediately when its package is missing.
            return child.wait(timeout=0.25) == 0
    except subprocess.TimeoutExpired:
        pass  # The browser process owns the new window.
    except OSError:
        return False
    if place:
        try:
            place()
        except OSError:
            pass  # The window was launched. Never open a second copy on a positioning error.
    return True


def open_dashboard_url(url, *, explorer=False):
    if IS_WINDOWS:
        browser = find_windows_app_browser()
        if browser and _open_app_window(browser, url, _windows_work_area(), explorer):
            return
    elif os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        if sys.platform.startswith("linux"):
            import linux_app
            browser = linux_app.app_browser()
            if browser:
                rect = linux_app.work_area()
                if _open_app_window(browser, url, _WorkArea(*rect) if rect else None, explorer):
                    return
        opener = shutil.which("xdg-open")
        if opener and not os.environ.get("BROWSER"):
            try:
                subprocess.Popen([opener, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                return
            except OSError:
                pass
    elif not explorer:
        print("Open this URL in a browser on this machine:\n" + url)
        return
    if not webbrowser.open(url):
        raise OSError("Unable to open the dashboard in a browser.")


def open_local_report():
    try:
        report_path = engine.write_html_report(
            engine.compute_payload(include_xai_events=True, include_conversations=True)
        )
        webbrowser.open(Path(report_path).resolve().as_uri())
    except Exception:
        pass


def serve():
    try:
        with lock(INSTANCE, wait=False), Dashboard() as server:
            if not Path(engine.PRICING_PATH).exists():
                atomic_text(Path(engine.PRICING_PATH), (SOURCE / "pricing.default.json").read_text(encoding="utf-8"))
            atomic_text(STATE, json.dumps({"port": server.server_port, "token": server.token}))
            dash_url = f"http://127.0.0.1:{server.server_port}/#key={server.token}"
            if IS_WINDOWS and os.environ.get("AI_USAGE_HUB_NO_TRAY") != "1":
                from win_panel import FloatingPanel
                server.panel = FloatingPanel(DATA, server, engine.compute_payload, read_preferences,
                                             lambda: open_dashboard_url(dash_url), _windows_work_area)
                server.panel.restore()
                start_windows_tray(
                    on_open=lambda: open_dashboard_url(dash_url),
                    on_report=open_local_report,
                    on_quit=server.quit,
                    panel=server.panel,
                    get_update=lambda: server.update_info,
                )
            threading.Thread(target=server.monitor_updates, name="aster-updates", daemon=True).start()
            try:
                server.serve_forever(poll_interval=0.2)
            finally:
                STATE.unlink(missing_ok=True)
    except BlockingIOError:
        pass


def launch(background=False, url_only=False):
    log = DATA / "dashboard.log"
    try:
        if log.is_file() and log.stat().st_size > MAX_LOG_BYTES:
            log.replace(DATA / "dashboard.log.1")
    except OSError:
        pass
    running = state()
    if running:
        try:
            send(running, "/api/health")
        except (OSError, URLError):
            running = None
    if not running:
        popen_kwargs = {"stdin": subprocess.DEVNULL, "cwd": SOURCE}
        if IS_WINDOWS:
            popen_kwargs["creationflags"] = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            )
            interp = pythonw_executable()
        else:
            popen_kwargs["start_new_session"] = True
            interp = sys.executable
        with log.open("ab") as output:
            subprocess.Popen([interp, "-B", __file__, "--serve"], stdout=output, stderr=output, **popen_kwargs)
        for _ in range(100):
            time.sleep(0.1)
            running = state()
            if running:
                try:
                    send(running, "/api/health", timeout=0.3)
                    break
                except (OSError, URLError):
                    running = None
    if not running:
        raise RuntimeError("The dashboard did not start. See " + str(log))
    if not background:
        url = running[0] + "/#key=" + running[1]
        if url_only:
            print(url)
            return
        open_dashboard_url(url)


def install(stage):
    stage = stage.resolve(strict=True)
    if stage.parent != DATA.resolve() or not (stage / "start").is_file():
        raise ValueError("The install folder is invalid.")
    backup = DATA / ".previous-program"
    with lock(DATA / ".install.lock"):
        stop()
        with lock(INSTANCE, wait=False):
            if backup.exists():
                if PROGRAM.exists():
                    shutil.rmtree(backup)
                else:
                    backup.replace(PROGRAM)
            if PROGRAM.exists():
                PROGRAM.replace(backup)
            try:
                stage.replace(PROGRAM)
                shortcut(SHORTCUT)
            except Exception:
                if PROGRAM.exists():
                    PROGRAM.replace(stage)
                if backup.exists():
                    backup.replace(PROGRAM)
                raise
            if backup.exists():
                shutil.rmtree(backup)


def main():
    parser = argparse.ArgumentParser()
    switch = parser.add_mutually_exclusive_group()
    switch.add_argument("--serve", action="store_true")
    switch.add_argument("--stop", action="store_true")
    switch.add_argument("--background", action="store_true")
    switch.add_argument("--install-stage", type=Path)
    switch.add_argument("--url", "--no-browser", action="store_true",
                        help="start the dashboard if needed and print its private local URL")
    args = parser.parse_args()
    if not IS_WINDOWS:
        os.umask(0o077)
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.serve:
        serve()
    elif args.stop:
        stop()
    elif args.install_stage:
        install(args.install_stage)
    else:
        launch(args.background, url_only=args.url)


if __name__ == "__main__":
    main()

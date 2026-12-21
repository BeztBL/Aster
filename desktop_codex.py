"""Isolated Codex login and quota reads for the local Windows/Linux dashboard.

No shell commands, web-provided executable paths or CLI output cross the bridge.
The saved account store is only accessed under the server's account lock.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading

from desktop_accounts import AccountError, DesktopAccounts


def codex_executable():
    """Prefer an explicit absolute path, then native binaries on the user's PATH."""
    explicit = os.environ.get("CODEX_CLI_PATH")
    windows = os.name == "nt"
    executable = "codex.exe" if windows else "codex"
    if explicit:
        candidates = [Path(explicit)]
    else:
        directories = [Path(p.strip('"')) for p in os.get_exec_path() if p]
        if not windows:
            directories.append(Path.home() / ".local/bin")
        candidates = []
        for directory in directories:
            if not directory.is_absolute():
                continue
            candidates.append(directory / executable)
            # Resolve the native executable installed by the official npm packages.
            # Running the shim would leave a child process alive on login cancellation.
            if windows and (directory / "codex.cmd").is_file():
                npm = directory / "node_modules/@openai"
                for layout in ("codex/vendor", "codex-win32-*/vendor",
                               "codex/node_modules/@openai/codex-win32-*/vendor"):
                    candidates.extend(npm.glob(layout + "/*-pc-windows-msvc/codex/codex.exe"))
        if windows and os.environ.get("LOCALAPPDATA"):
            apps = Path(os.environ["LOCALAPPDATA"]) / "OpenAI/Codex/bin"
            candidates.extend(sorted(apps.glob("*/codex.exe"), key=lambda p: p.stat().st_mtime, reverse=True))
    for candidate in candidates:
        if (candidate.is_absolute() and candidate.is_file() and os.access(candidate, os.X_OK)
                and (not windows or candidate.suffix.lower() == ".exe")):
            return str(candidate)
    raise AccountError("cli_missing")


def _start(executable, home, login=False):
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("OPENAI_", "CODEX_", "CHATGPT_", "AI_USAGE_HUB_"))}
    env["CODEX_HOME"] = str(home)
    (home / "config.toml").write_text('cli_auth_credentials_store = "file"\n[analytics]\nenabled = false\n',
                                      encoding="utf-8")
    args = ["login"] if login else ["app-server", "--listen", "stdio://"]
    stream = subprocess.DEVNULL if login else subprocess.PIPE
    return subprocess.Popen([executable, *args], cwd=home, env=env, stdin=stream, stdout=stream,
                            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            start_new_session=os.name != "nt")


def _stop(process):
    if process.poll() is None:
        process.kill()
        process.wait(timeout=5)


def _write(process, message):
    process.stdin.write(json.dumps(message).encode() + b"\n")
    process.stdin.flush()


def _result(process, ident):
    for _ in range(128):
        line = process.stdout.readline(1024 * 1024)
        if not line or not line.endswith(b"\n"):
            break
        message = json.loads(line)
        if message.get("id") == ident:
            if isinstance(message.get("result"), dict):
                return message["result"]
            break
    raise AccountError("quota_unavailable")


def _read_auth(home):
    path = home / "auth.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise AccountError("no_login")
    return path.read_bytes()


def _quota(executable, auth):
    with tempfile.TemporaryDirectory(prefix="aster-quota-") as folder:
        home = Path(folder)
        (home / "auth.json").write_bytes(auth)
        with _start(executable, home) as process:
            timeout = threading.Timer(18, _stop, args=(process,))
            timeout.daemon = True
            timeout.start()
            try:
                _write(process, {"id": 1, "method": "initialize", "params": {
                    "clientInfo": {"name": "aster", "title": "Aster", "version": "1.9.0"}}})
                _result(process, 1)
                _write(process, {"method": "initialized"})
                _write(process, {"id": 2, "method": "account/rateLimits/read"})
                result = _result(process, 2)
                limits = (result.get("rateLimitsByLimitId") or {}).get("codex") or result.get("rateLimits")
                if not isinstance(limits, dict):
                    raise AccountError("quota_unavailable")
                return limits, _read_auth(home)
            finally:
                timeout.cancel()
                _stop(process)


class AccountService:
    """One instance per dashboard server. Only explicit requests run Codex."""

    def __init__(self, data_dir, codex_home):
        self.store = DesktopAccounts(data_dir, codex_home)
        self.lock = threading.RLock()
        self.login = None
        self.closed = False

    def close(self):
        with self.lock:
            self.closed = True
            self._cancel()

    def _cancel(self, expected=None):
        with self.lock:
            if not self.login or (expected is not None and self.login[0] is not expected):
                return
            process, folder, timer = self.login
            self.login = None
            timer.cancel()
            try:
                _stop(process)
            finally:
                folder.cleanup()

    def _login(self, action):
        if action == "cancelLogin":
            self._cancel()
            return self.store.handle({"action": "list"})
        if action == "login" and not self.login:
            binary = codex_executable()
            folder = tempfile.TemporaryDirectory(prefix="aster-login-")
            try:
                process = _start(binary, Path(folder.name), login=True)
            except OSError:
                folder.cleanup()
                raise AccountError("login_failed") from None
            timer = threading.Timer(300, self._cancel, args=(process,))
            timer.daemon = True
            self.login = process, folder, timer
            timer.start()
        if not self.login:
            return dict(self.store.handle({"action": "list"}), login="failed")
        process, folder, _ = self.login
        if process.poll() is None:
            return dict(self.store.handle({"action": "list"}), login="pending")
        try:
            if process.returncode != 0:
                raise AccountError("login_failed")
            snapshot = self.store.import_login(_read_auth(Path(folder.name)))
            return dict(snapshot, login="complete")
        except (AccountError, OSError):
            return dict(self.store.handle({"action": "list"}), login="failed")
        finally:
            self._cancel()

    def _refresh(self):
        snapshot = self.store.handle({"action": "list"})
        ids = [a["id"] for a in snapshot["accounts"] if a["kind"] == "account"]
        if not ids:
            return snapshot
        binary = codex_executable()
        updated = 0
        with ThreadPoolExecutor(max_workers=3) as pool:
            tasks = []
            for ident in ids:
                try:
                    auth = self.store.profile_auth(ident)
                except (AccountError, OSError):
                    continue
                tasks.append((ident, auth, pool.submit(_quota, binary, auth)))
            for ident, previous, task in tasks:
                try:
                    limits, auth = task.result()
                    if previous != auth:
                        self.store.refresh_auth(ident, previous, auth)
                    self.store.update_quota(ident, limits)
                    updated += 1
                except (AccountError, OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
                    continue
        if not updated:
            raise AccountError("quota_unavailable")
        return dict(self.store.handle({"action": "list"}), refreshFailed=len(ids) - updated)

    def handle(self, request):
        if not isinstance(request, dict) or not isinstance(request.get("action"), str):
            raise AccountError("invalid_request")
        # A save triggers near-simultaneous list refreshes in both windows.
        # Wait for brief writes, but stay responsive during slow quota reads.
        if not self.lock.acquire(timeout=1):
            raise AccountError("busy")
        try:
            if self.closed:
                raise AccountError("busy")
            action = request["action"]
            if action in ("login", "loginStatus", "cancelLogin", "refresh"):
                if set(request) != {"action"}:
                    raise AccountError("invalid_request")
                return self._refresh() if action == "refresh" else self._login(action)
            return self.store.handle(request)
        finally:
            self.lock.release()

"""Isolated Codex login and quota reads for the local Windows/Linux dashboard.

No shell commands, web-provided executable paths or CLI output cross the bridge.
The saved account store is only accessed under the server's account lock.
"""
from concurrent.futures import ThreadPoolExecutor, wait
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import threading
import time

from desktop_accounts import AccountError, DesktopAccounts, plan_type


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
            if not directory.is_absolute() or not os.path.isdir(directory):
                continue
            candidates.append(directory / executable)
            # Resolve the native executable installed by the official npm packages.
            # Running the shim would leave a child process alive on login cancellation.
            if windows and os.path.isfile(directory / "codex.cmd"):
                npm = directory / "node_modules/@openai"
                for layout in ("codex/vendor", "codex-win32-*/vendor",
                               "codex/node_modules/@openai/codex-win32-*/vendor"):
                    try:
                        for subfolder in ("codex", "bin"):
                            candidates.extend(npm.glob(layout + f"/*-pc-windows-msvc/{subfolder}/codex.exe"))
                    except OSError:
                        # PATH can contain an offline share or a locked drive.
                        continue
        if windows and os.environ.get("LOCALAPPDATA"):
            apps = Path(os.environ["LOCALAPPDATA"]) / "OpenAI/Codex/bin"
            try:
                candidates.extend(sorted(apps.glob("*/codex.exe"), key=lambda p: p.stat().st_mtime, reverse=True))
            except OSError:
                pass
    for candidate in candidates:
        if (candidate.is_absolute() and os.path.isfile(candidate) and os.access(candidate, os.X_OK)
                and (not windows or candidate.suffix.lower() == ".exe")):
            return str(candidate)
    raise AccountError("cli_missing")


def _start(executable, home, login=False, system_proxy=None):
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("OPENAI_", "CODEX_", "CHATGPT_", "AI_USAGE_HUB_"))}
    env["CODEX_HOME"] = str(home)
    config = 'cli_auth_credentials_store = "file"\n[analytics]\nenabled = false\n'
    if isinstance(system_proxy, bool):
        config += "[features]\nrespect_system_proxy = " + ("true" if system_proxy else "false") + "\n"
    (home / "config.toml").write_text(config, encoding="utf-8")
    args = ["login"] if login else ["app-server", "--listen", "stdio://"]
    stream = subprocess.DEVNULL if login else subprocess.PIPE
    return subprocess.Popen([executable, *args], cwd=home, env=env, stdin=stream, stdout=stream,
                            stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            start_new_session=os.name != "nt")


def _stop(process):
    if process.returncode is not None:
        return
    try:
        # A Linux npm launcher can leave a native child holding our stdout
        # pipe. Only target the private session created in _start above.
        if os.name == "posix" and os.getsid(process.pid) == process.pid:
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
    except ProcessLookupError:
        pass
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


def _codex_limits(result):
    # A model-specific default bucket is not the user's Codex quota. Older
    # CLIs may omit limitId or only provide the legacy rateLimits bucket.
    by_id = result.get("rateLimitsByLimitId")
    primary = by_id.get("codex") if isinstance(by_id, dict) else None
    legacy = result.get("rateLimits")
    for bucket in (primary, legacy):
        if DesktopAccounts.quota_windows(bucket):
            # Some versions put planType only on the single-bucket view.
            # Never borrow a plan from a model-specific limit.
            if (bucket is primary and not plan_type(bucket.get("planType"))
                    and isinstance(legacy, dict) and legacy.get("limitId") in (None, "", "codex")):
                plan = plan_type(legacy.get("planType"))
                if plan:
                    return dict(bucket, planType=plan)
            return bucket
    raise AccountError("quota_unavailable")


def _account_plan(process):
    # The quota snapshot can omit planType. Reuse the same isolated CLI
    # session without requesting a login refresh. An unresponsive optional
    # read must not hold up a valid quota for the full CLI timeout.
    timeout = threading.Timer(2, _stop, args=(process,))
    timeout.daemon = True
    timeout.start()
    try:
        _write(process, {"id": 3, "method": "account/read", "params": {"refreshToken": False}})
        account = _result(process, 3).get("account")
        if isinstance(account, dict) and account.get("type") == "chatgpt":
            return plan_type(account.get("planType"))
    except (AccountError, OSError, ValueError, AttributeError):
        pass
    finally:
        timeout.cancel()
    return None


def _quota(executable, auth, system_proxy=None):
    with tempfile.TemporaryDirectory(prefix="aster-quota-") as folder:
        home = Path(folder)
        (home / "auth.json").write_bytes(auth)
        with _start(executable, home, system_proxy=system_proxy) as process:
            timeout = threading.Timer(18, _stop, args=(process,))
            timeout.daemon = True
            timeout.start()
            try:
                _write(process, {"id": 1, "method": "initialize", "params": {
                    "clientInfo": {"name": "aster", "title": "Aster", "version": "2.0.0"}}})
                _result(process, 1)
                _write(process, {"method": "initialized"})
                _write(process, {"id": 2, "method": "account/rateLimits/read"})
                limits = _codex_limits(_result(process, 2))
                if not plan_type(limits.get("planType")):
                    limits = dict(limits, planType=_account_plan(process))
                return limits, _read_auth(home)
            finally:
                timeout.cancel()
                _stop(process)


class AccountService:
    """Share one bounded quota reader across all local dashboard windows."""

    # One clock for all browser tabs. Keep the same minimum ages as AsterAccounts.swift.
    POLL_MIN_SECONDS = 15
    OPEN_MIN_SECONDS = 5

    def __init__(self, data_dir, codex_home):
        self.store = DesktopAccounts(data_dir, codex_home)
        self.lock = threading.RLock()
        self.login = None
        self.closed = False
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="aster-quota")
        self.pending = {}
        self.next_read = {}
        self.failures = {}

    def close(self):
        with self.lock:
            self.closed = True
            self._cancel()
        # A pending worker may need the lock to discard its result during shutdown.
        self.pool.shutdown(wait=False, cancel_futures=True)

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
                process = _start(binary, Path(folder.name), login=True, system_proxy=self.store.system_proxy())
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
            return dict(self._new_login(snapshot), login="complete")
        except (AccountError, OSError):
            return dict(self.store.handle({"action": "list"}), login="failed")
        finally:
            self._cancel()

    def _new_login(self, snapshot):
        ident = snapshot.pop("importedID")
        # A corrected login shouldn't inherit the old credential's retry delay.
        self.next_read.pop(ident, None)
        self.failures.pop(ident, None)
        return snapshot

    def _read_quota(self, ident):
        # Only the short reads and writes need the profile lock. A slow or
        # unreachable account must not hold up another account or a switch.
        success = False
        try:
            with self.lock:
                if self.closed:
                    return False
                previous = self.store.profile_auth(ident)
            limits, auth = _quota(codex_executable(), previous, self.store.system_proxy())
            with self.lock:
                if self.closed or ident not in self.next_read or self.store.profile_auth(ident) != previous:
                    return False
                if previous != auth:
                    self.store.refresh_auth(ident, previous, auth)
                self.store.update_quota(ident, limits)
                success = True
        except (AccountError, OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError):
            pass
        finally:
            with self.lock:
                self.pending.pop(ident, None)
                if success:
                    self.failures.pop(ident, None)
                elif ident in self.next_read and not self.closed:
                    count = min(self.failures.get(ident, 0) + 1, 3)
                    self.failures[ident] = count
                    self.next_read[ident] = time.monotonic() + 25 * 2 ** (count - 1)
        return success

    def _schedule(self, snapshot, scope, manual=False, opened=False):
        now = time.monotonic()
        jobs = []
        for row in sorted(snapshot["accounts"], key=lambda a: not a["active"]):
            if row["kind"] != "account" or (scope == "active" and not row["active"]):
                continue
            ident = row["id"]
            if ident not in self.pending:
                deadline = self.next_read.get(ident, 0)
                if not manual and now < deadline:
                    # Failed reads keep their backoff. Successful reads can be
                    # repeated after 5s on open, or when a reset just passed.
                    if ident in self.failures:
                        continue
                    fetched = row.get("fetchedAt") or 0
                    due = any(fetched < (row.get(key) or 0) <= time.time() for key in ("reset5", "reset7"))
                    last = deadline - self.POLL_MIN_SECONDS
                    if not due and (not opened or now - last < self.OPEN_MIN_SECONDS):
                        continue
                self.next_read[ident] = now + self.POLL_MIN_SECONDS
                self.pending[ident] = self.pool.submit(self._read_quota, ident)
            jobs.append(self.pending[ident])
        return jobs

    def _status(self, snapshot):
        for row in snapshot["accounts"]:
            if row["kind"] != "account":
                continue
            ident = row["id"]
            row["refreshing"] = ident in self.pending
            row["failed"] = ident in self.failures
            row["stale"] = row["stale"] or row["failed"]
        return snapshot

    def handle(self, request):
        if not isinstance(request, dict) or not isinstance(request.get("action"), str):
            raise AccountError("invalid_request")
        action = request["action"]
        with self.lock:
            if self.closed:
                raise AccountError("busy")
            if action == "pollQuota":
                opened = request.get("opened", False)
                if (set(request) - {"action", "scope", "opened"} or type(opened) is not bool
                        or request.get("scope") not in ("all", "active")):
                    raise AccountError("invalid_request")
                snapshot = self.store.handle({"action": "list"})
                self._schedule(snapshot, request["scope"], opened=opened)
                return self._status(snapshot)
            if action in ("login", "loginStatus", "cancelLogin", "refresh"):
                if set(request) != {"action"}:
                    raise AccountError("invalid_request")
                if action != "refresh":
                    return self._status(self._login(action))
                snapshot = self.store.handle({"action": "list"})
                if any(a["kind"] == "account" and a["id"] not in self.pending for a in snapshot["accounts"]):
                    codex_executable()  # Preserve the helpful CLI installation error for manual refreshes.
                jobs = self._schedule(snapshot, "all", manual=True)
                if not jobs:
                    return snapshot
            else:
                snapshot = self.store.handle(request)
                if action == "capture":
                    self._new_login(snapshot)
                if action == "remove":
                    ident = request["id"]
                    self.next_read.pop(ident, None)
                    self.failures.pop(ident, None)
                return self._status(snapshot)
        # Manual refresh keeps its synchronous result for existing callers.
        # Concurrent list reads can still observe each profile as it finishes.
        done, _ = wait(jobs, timeout=24)
        updated = sum(job.result() for job in done if not job.cancelled())
        if not updated:
            raise AccountError("quota_unavailable")
        with self.lock:
            snapshot = self._status(self.store.handle({"action": "list"}))
            return dict(snapshot, refreshFailed=len(jobs) - updated)

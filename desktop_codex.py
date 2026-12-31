"""Isolated Codex login and quota reads for the local Windows/Linux dashboard.

No shell commands, web-provided executable paths or CLI output cross the bridge.
The saved account store is only accessed under the server's account lock.
"""
from concurrent.futures import ThreadPoolExecutor, wait
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import NamedTuple, Optional

from desktop_accounts import AccountError, DesktopAccounts, login_stamp, plan_type
from release_updates import CURRENT_VERSION


_READ_ERRORS = (AccountError, OSError, ValueError, TypeError, AttributeError, KeyError,
                RecursionError, subprocess.SubprocessError)


class _QuotaError(AccountError):
    """Carry an isolated CLI rotation to the store, never to the dashboard."""

    def __init__(self, code, updated=None):
        super().__init__(code)
        self.updated = updated


class _Failure(NamedTuple):
    code: str
    stamp: Optional[str]
    count: int


_HTTP_STATUS = r"(?:http(?:/\d(?:\.\d)?)?|(?:status|error)(?: code)?)\s*[:=]?\s*"
_PROXY_ERROR = re.compile(
    rf"\b(?:{_HTTP_STATUS}407|proxy(?: error)?[: ]+(?:unauthorized|authentication required))\b"
)
_AUTH_ERROR = re.compile(
    rf"\b(?:unauthorized|{_HTTP_STATUS}401"
    r"|invalid grant|invalid refresh token|token (?:has been |was |is )?(?:invalidated|revoked)"
    r"|refresh token (?:has |was |is )?"
    r"(?:already )?(?:been )?(?:expired|reused|revoked|invalid|used)"
    r"|not (?:logged|signed) in|(?:login|sign in|authentication) required"
    r"|(?:log|sign) in again)\b"
)


def _error_fields(error, depth=0):
    # CLI versions report HTTP status in different places. Only inspect error
    # fields and never echo a response body, request URL or bearer token.
    if isinstance(error, dict) and depth < 4:
        for key in ("code", "status", "statusCode", "status_code", "httpStatus", "http_status",
                    "httpStatusCode", "http_status_code", "error", "message", "error_description",
                    "data", "codexErrorInfo", "httpConnectionFailed"):
            if key in error:
                yield from _error_fields(error[key], depth + 1)
    elif isinstance(error, (str, int)):
        yield str(error).lower().strip().replace("_", " ").replace("-", " ")


def _login_required(error):
    fields = tuple(_error_fields(error))
    # A proxy challenge can have a generic "Unauthorized" message alongside
    # HTTP 407. Retrying the network must remain possible with the same login.
    if any(text == "407" or _PROXY_ERROR.search(text) for text in fields):
        return False
    return any(text in ("401", "revoked", "invalidated") or _AUTH_ERROR.search(text) for text in fields)


def _linux_npm_binary(candidate):
    # A desktop session may find a symlink to the npm launcher but lack Node
    # on PATH. Only unwrap that specific launcher, never a custom command.
    try:
        shim = candidate.resolve(strict=True)
        if shim.parts[-4:] != ("@openai", "codex", "bin", "codex.js") or shutil.which("node"):
            return candidate
        with shim.open("rb") as stream:
            if stream.readline(128).strip() != b"#!/usr/bin/env node":
                return candidate
        machine = os.uname().machine
        cpu = {"x86_64": "x64", "aarch64": "arm64"}.get(machine)
        if not cpu:
            return candidate
        root = shim.parents[1]
        manifest = json.loads((root / "package.json").read_text(encoding="utf-8"))
        if (not isinstance(manifest, dict) or manifest.get("name") != "@openai/codex"
                or not isinstance(manifest.get("bin"), dict)
                or manifest["bin"].get("codex") not in ("bin/codex.js", "./bin/codex.js")):
            return candidate
        package = "codex-linux-" + cpu
        for base in (root / "node_modules/@openai" / package, root.parent / package, root):
            for folder in ("bin", "codex"):
                native = base / "vendor" / (machine + "-unknown-linux-musl") / folder / "codex"
                if os.path.isfile(native) and os.access(native, os.X_OK):
                    with native.open("rb") as stream:
                        if stream.read(4) == b"\x7fELF":
                            return native
    except (OSError, RuntimeError, ValueError):
        pass
    return candidate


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
            return str(_linux_npm_binary(candidate) if sys.platform.startswith("linux") else candidate)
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
        if isinstance(message, dict) and message.get("id") == ident:
            if message.get("error") is not None:
                if _login_required(message["error"]):
                    raise AccountError("login_required")
                break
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
        try:
            with _start(executable, home, system_proxy=system_proxy) as process:
                timeout = threading.Timer(18, _stop, args=(process,))
                timeout.daemon = True
                timeout.start()
                try:
                    _write(process, {"id": 1, "method": "initialize", "params": {
                        "clientInfo": {"name": "aster", "title": "Aster", "version": CURRENT_VERSION}}})
                    _result(process, 1)
                    _write(process, {"method": "initialized"})
                    _write(process, {"id": 2, "method": "account/rateLimits/read"})
                    limits = _codex_limits(_result(process, 2))
                    if not plan_type(limits.get("planType")):
                        limits = dict(limits, planType=_account_plan(process))
                finally:
                    timeout.cancel()
                    _stop(process)
        except _READ_ERRORS as error:
            # A quota timeout can follow a successful token rotation. Losing
            # that rotation would reuse a spent refresh token on the next poll.
            try:
                updated = _read_auth(home)
            except (AccountError, OSError):
                updated = None
            denied = isinstance(error, AccountError) and str(error) == "login_required"
            raise _QuotaError("login_required" if denied else "quota_unavailable",
                              updated if updated != auth else None) from None
        return limits, _read_auth(home)


class AccountService:
    """Share one bounded quota reader across all local dashboard windows."""

    # One clock for all browser tabs. Keep the same minimum ages as AsterAccounts.swift.
    POLL_MIN_SECONDS = 15
    OPEN_MIN_SECONDS = 5

    def __init__(self, data_dir, codex_home):
        self.store = DesktopAccounts(data_dir, codex_home)
        self.lock = threading.RLock()
        self.login = None
        self.login_target = None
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
            self.login_target = None
            timer.cancel()
            try:
                _stop(process)
            finally:
                folder.cleanup()

    def _login(self, action, target=None):
        if action == "cancelLogin":
            self._cancel()
            return self.store.handle({"action": "list"})
        if action == "login" and self.login and self.login_target != target:
            raise AccountError("busy")
        if action == "login" and not self.login:
            if target is not None and not any(
                    a["id"] == target and a["kind"] == "account"
                    for a in self.store.handle({"action": "list"})["accounts"]):
                raise AccountError("missing")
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
            self.login_target = target
            timer.start()
        if not self.login:
            return dict(self.store.handle({"action": "list"}), login="failed")
        process, folder, _ = self.login
        if process.poll() is None:
            return dict(self.store.handle({"action": "list"}), login="pending")
        try:
            if process.returncode != 0:
                raise AccountError("login_failed")
            snapshot = self.store.import_login(_read_auth(Path(folder.name)), target=self.login_target)
            return dict(self._new_login(snapshot), login="complete")
        except (AccountError, OSError):
            return dict(self.store.handle({"action": "list"}), login="failed")
        finally:
            self._cancel()

    def _new_login(self, snapshot):
        ident = snapshot.pop("importedID")
        # Re-saving an identical rejected login cannot repair a spent token.
        if self._failure(ident) != "login_required":
            self._forget(ident)
            if ident in self.pending:
                # An identical capture can race a real token rotation. The
                # worker still validates the exact credential before writing.
                self.next_read[ident] = 0
        return snapshot

    def _forget(self, ident):
        self.next_read.pop(ident, None)
        self.failures.pop(ident, None)

    def _failure(self, ident):
        failure = self.failures.get(ident)
        if not failure:
            return None
        try:
            stamp = login_stamp(self.store.profile_auth(ident))
        except _READ_ERRORS:
            return failure.code
        if stamp == failure.stamp:
            return failure.code
        # A saved login was replaced or Codex rotated the live credentials.
        self._forget(ident)
        return None

    def _failed(self, ident, code, auth):
        failure = self.failures.get(ident)
        count = min(failure.count + 1, 3) if failure else 1
        self.failures[ident] = _Failure(code, login_stamp(auth) if auth else None, count)
        self.next_read[ident] = time.monotonic() + 25 * 2 ** (count - 1)

    def _read_quota(self, ident):
        # Only the short reads and writes need the profile lock. A slow or
        # unreachable account must not hold up another account or a switch.
        previous = saved = auth = code = None
        try:
            try:
                with self.lock:
                    if self.closed or ident not in self.next_read:
                        return False
                    previous, saved = self.store.profile_state(ident)
                limits, auth = _quota(codex_executable(), previous, self.store.system_proxy())
            except _READ_ERRORS as error:
                code = "quota_unavailable"
                if isinstance(error, AccountError):
                    if str(error) in ("login_required", "no_login"):
                        code = "login_required"
                    elif str(error) == "cli_missing":
                        code = "cli_missing"
                if isinstance(error, _QuotaError):
                    auth = error.updated
            with self.lock:
                if self.closed or ident not in self.next_read:
                    return False
                try:
                    if previous is not None:
                        current, current_saved = self.store.profile_state(ident)
                        if current != previous or current_saved not in (saved, previous):
                            # Neither the result nor its error belongs to the new login.
                            self._forget(ident)
                            return False
                        if auth is not None and (auth != previous or (not code and saved != previous)):
                            self.store.refresh_auth(ident, previous, auth, saved)
                            previous = auth
                    if not code:
                        self.store.update_quota(ident, limits)
                        self.failures.pop(ident, None)
                        return True
                except _READ_ERRORS:
                    code = code or "quota_unavailable"
                self._failed(ident, code, previous)
                return False
        finally:
            with self.lock:
                self.pending.pop(ident, None)

    def _schedule(self, snapshot, scope, manual=False, opened=False):
        now = time.monotonic()
        jobs = []
        for row in sorted(snapshot["accounts"], key=lambda a: not a["active"]):
            if row["kind"] != "account" or (scope == "active" and not row["active"]):
                continue
            ident = row["id"]
            if ident not in self.pending:
                if self._failure(ident) == "login_required":
                    continue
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
            row["quotaError"] = self._failure(ident)
            row["needsLogin"] = row["quotaError"] == "login_required"
            row["failed"] = row["quotaError"] is not None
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
                if set(request) != {"action"} and not (
                        action == "login" and set(request) == {"action", "id"} and isinstance(request["id"], str)):
                    raise AccountError("invalid_request")
                if action != "refresh":
                    return self._status(self._login(action, request.get("id")))
                snapshot = self.store.handle({"action": "list"})
                subscriptions = [a["id"] for a in snapshot["accounts"] if a["kind"] == "account"]
                jobs = self._schedule(snapshot, "all", manual=True)
                if not jobs:
                    return dict(self._status(snapshot), refreshFailed=len(subscriptions))
            else:
                if (action in ("review", "switch") and isinstance(request.get("id"), str)
                        and self._failure(request["id"]) == "login_required"):
                    self.store.approval = None
                    raise AccountError("login_required")
                snapshot = self.store.handle(request)
                if action == "capture":
                    self._new_login(snapshot)
                if action == "remove":
                    ident = request["id"]
                    self._forget(ident)
                    if self.login_target == ident:
                        # A second dashboard may have been repairing this
                        # profile. A late sign-in must not recreate it.
                        try:
                            self._cancel()
                        except (OSError, subprocess.SubprocessError):
                            pass  # The deletion has already committed.
                return self._status(snapshot)
        # Manual refresh keeps its synchronous result for existing callers.
        # Concurrent list reads can still observe each profile as it finishes.
        done, _ = wait(jobs, timeout=24)
        updated = sum(job.result() for job in done if not job.cancelled())
        with self.lock:
            snapshot = self._status(self.store.handle({"action": "list"}))
            # Keep the actionable install error while preserving per-profile
            # failures for list requests and other windows.
            if not updated and any(a.get("quotaError") == "cli_missing" for a in snapshot["accounts"]):
                raise AccountError("cli_missing")
            return dict(snapshot, refreshFailed=len(subscriptions) - updated)

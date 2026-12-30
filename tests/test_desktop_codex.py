"""Exercise CLI boundaries and protected loopback routes with synthetic data."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request

import desktop_app as app
import desktop_codex as codex
from desktop_accounts import AccountError, _tomllib

LOGIN = b'{"tokens":{"account_id":"demo-account","access_token":"synthetic-access"}}'
FAKE_CLI = """
import json, os, pathlib, sys, time
home = pathlib.Path(os.environ['CODEX_HOME'])
assert not os.environ.get('OPENAI_API_KEY')
assert 'cli_auth_credentials_store = "file"' in (home / 'config.toml').read_text()
assert home.resolve() == pathlib.Path.cwd().resolve()
if sys.argv[1:] == ['login']:
    (home / 'auth.json').write_bytes(%r)
else:
    assert sys.argv[1:] == ['app-server','--listen','stdio://']
    assert json.loads(input())['method']=='initialize'
    print(json.dumps(dict(id=1,result={})), flush=True)
    assert json.loads(input())['method']=='initialized'
    assert json.loads(input())['method']=='account/rateLimits/read'
    (home / 'auth.json').write_bytes((home/'auth.json').read_bytes().replace(b'synthetic-access', b'synthetic-refreshed'))
    limits = dict(primary=dict(usedPercent=25, windowDurationMins=300, resetsAt=1999999999),
                  secondary=dict(usedPercent=15, windowDurationMins=10080, resetsAt=1999999999),planType='plus')
    print(json.dumps(dict(method='notice', params={})),flush=True)
    print(json.dumps(dict(id=2,result=dict(rateLimitsByLimitId=dict(codex=limits)))),flush=True)
    time.sleep(10)
""" % LOGIN


class AccountServiceTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name) / 'Codex Home'
        self.service = codex.AccountService(Path(root.name) / 'data', self.home)
        self.addCleanup(self.service.close)

    def test_cli_skips_an_unavailable_path_directory(self):
        folder = self.home.parent / "available"
        folder.mkdir()
        exe = folder / ("codex.exe" if os.name == "nt" else "codex")
        exe.write_bytes(b"fixture")
        exe.chmod(0o700)
        with patch.dict(os.environ, CODEX_CLI_PATH="", PATH=os.pathsep.join(
                (str(self.home.parent / "locked"), str(folder)))):
            self.assertEqual(codex.codex_executable(), str(exe))

    @unittest.skipUnless(os.name == "posix", "Linux npm symlinks")
    def test_linux_npm_without_node_on_desktop_path(self):
        root = self.home.parent
        npm = root / "npm prefix/lib/node_modules/@openai"
        package = npm / "codex"
        shim = package / "bin/codex.js"
        shim.parent.mkdir(parents=True)
        shim.write_text("#!/usr/bin/env node\n")
        shim.chmod(0o700)
        launcher = root / ".local/bin/codex"
        launcher.parent.mkdir(parents=True)
        launcher.symlink_to(shim)
        with patch.dict(os.environ, HOME=str(root), PATH=str(root / "empty"), CODEX_CLI_PATH=""), \
             patch.object(sys, "platform", "linux"):
            for machine, cpu, base, subfolder in (
                    ("x86_64", "x64", npm, "bin"),
                    ("aarch64", "arm64", package / "node_modules/@openai", "codex")):
                with self.subTest(machine=machine), \
                     patch.object(os, "uname", return_value=SimpleNamespace(machine=machine)):
                    native = (base / ("codex-linux-" + cpu) / "vendor" /
                              (machine + "-unknown-linux-musl") / subfolder / "codex")
                    native.parent.mkdir(parents=True)
                    native.write_bytes(b"#!/bin/sh\n")
                    native.chmod(0o700)
                    manifest = package / "package.json"
                    manifest.write_text('{"name":"@openai/codex","bin":{"codex":"bin/codex.js"}}')
                    self.assertEqual(codex.codex_executable(), str(launcher))
                    native.write_bytes(b"\x7fELF")
                    self.assertEqual(codex.codex_executable(), str(native.resolve()))
                    with patch.dict(os.environ, CODEX_CLI_PATH=str(launcher)):
                        self.assertEqual(codex.codex_executable(), str(native.resolve()))
                    with patch.object(codex.shutil, "which", return_value="/usr/bin/node"):
                        self.assertEqual(codex.codex_executable(), str(launcher))
                    manifest.write_text('{"name":"custom","bin":{"codex":"bin/codex.js"}}')
                    self.assertEqual(codex.codex_executable(), str(launcher))

    def test_isolated_login_and_quota(self):
        popen = subprocess.Popen
        def fake(command, **kwargs):
            self.assertEqual(command[0], 'mock-codex')
            return popen([sys.executable, '-c', FAKE_CLI, *command[1:]], **kwargs)

        with patch.dict(os.environ, OPENAI_API_KEY="sentinel"), \
             patch.object(codex, 'codex_executable', return_value='mock-codex'), \
             patch.object(subprocess, 'Popen', side_effect=fake):
            snapshot = self.service.handle(dict(action='login'))
            if snapshot['login'] == 'pending':
                process, folder, _ = self.service.login
                process.wait(timeout=10)
                snapshot = self.service.handle(dict(action='loginStatus'))
                self.assertFalse(Path(folder.name).exists())
            self.assertEqual(snapshot['login'], 'complete')
            account = snapshot['accounts'][0]
            self.assertFalse(account['active'])
            self.assertFalse(self.home.exists())
            snapshot = self.service.handle(dict(action='refresh'))
            row = snapshot['accounts'][0]
            self.assertEqual((row['five'], row['week']), (75, 85))
            self.assertNotIn('synthetic', json.dumps(snapshot))
            self.assertIn(b'synthetic-refreshed', self.service.store.profile_auth(account['id']))
            self.assertFalse(self.home.exists())

    @unittest.skipUnless(_tomllib, "Needs a compatible TOML reader")
    def test_isolated_cli_inherits_only_the_explicit_system_proxy_preference(self):
        self.home.mkdir()
        config = self.home / "config.toml"
        config.write_text('notify = ["custom-hook"]\nmodel_provider = "external"\n'
                          '[features]\nrespect_system_proxy = true\n'
                          '[model_providers.external]\nexperimental_bearer_token = "example-private-key"\n',
                          encoding="utf-8")
        original = config.read_bytes()
        popen = subprocess.Popen
        def fake(command, **kwargs):
            private = (Path(kwargs["cwd"]) / "config.toml").read_text(encoding="utf-8")
            self.assertEqual(_tomllib.loads(private), dict(
                cli_auth_credentials_store="file", analytics=dict(enabled=False),
                features=dict(respect_system_proxy=True)))
            return popen([sys.executable, "-c", FAKE_CLI, *command[1:]], **kwargs)

        with patch.object(codex, 'codex_executable', return_value='mock-codex'), \
             patch.object(subprocess, 'Popen', side_effect=fake):
            snapshot = self.service.handle(dict(action="login"))
            if snapshot["login"] == "pending":
                self.service.login[0].wait(timeout=10)
                snapshot = self.service.handle(dict(action="loginStatus"))
            self.assertEqual(snapshot["login"], "complete")
            self.assertEqual(self.service.handle(dict(action="refresh"))["accounts"][0]["five"], 75)
        self.assertEqual(config.read_bytes(), original)
        for source, expected in (('respect_system_proxy = false', False),
                                 ('[features]\nrespect_system_proxy = "true"', None),
                                 ('[other]\nrespect_system_proxy = true', None),
                                 ('invalid', None)):
            config.write_text(source, encoding="utf-8")
            self.assertIs(self.service.store.system_proxy(), expected)

    def test_optional_plan_timeout_still_returns_usable_quota(self):
        script = FAKE_CLI.replace("planType='plus'", "planType=None")
        popen = subprocess.Popen
        def fake(command, **kwargs):
            return popen([sys.executable, "-c", script, *command[1:]], **kwargs)

        started = time.monotonic()
        with patch.object(subprocess, 'Popen', side_effect=fake):
            limits, _ = codex._quota("mock-codex", LOGIN)
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual(limits["primary"]["usedPercent"], 25)
        self.assertIsNone(limits.get("planType"))

    @unittest.skipUnless(os.name == "posix", "Private CLI sessions are POSIX-only")
    def test_stopping_cli_wrapper_closes_inherited_stdout(self):
        import select
        child = "import time; print('ready', flush=True); time.sleep(10)"
        wrapper = ("import subprocess,sys,time; "
                   f"subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(10)")
        with subprocess.Popen([sys.executable, "-c", wrapper], start_new_session=True,
                              stdout=subprocess.PIPE) as process:
            self.assertEqual(process.stdout.readline(), b"ready\n")
            codex._stop(process)
            self.assertTrue(select.select([process.stdout], [], [], 2)[0])
            self.assertEqual(process.stdout.read(), b"")

    def _poll(self, scope="active"):
        return self.service.handle(dict(action="pollQuota", scope=scope))["accounts"]

    def _settled(self):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            rows = self.service.handle(dict(action="list"))["accounts"]
            if not any(a.get("refreshing") for a in rows):
                return rows
            time.sleep(0.01)
        self.fail("quota job did not finish")

    @staticmethod
    def _cli(script):
        popen = subprocess.Popen
        def fake(command, **kwargs):
            return popen([sys.executable, "-c", script, *command[1:]], **kwargs)
        return patch.object(subprocess, "Popen", side_effect=fake)

    def test_cli_errors_are_classified_without_echoing_the_payload(self):
        denied = [
            {"code": 401}, {"data": {"statusCode": 401}}, {"data": {"error": "invalid_grant"}},
            {"data": {"codexErrorInfo": {"httpStatusCode": 401}}},
            {"data": {"codexErrorInfo": {"httpConnectionFailed": {"httpStatusCode": 401}}}},
            {"data": {"http_status": 401}}, {"data": {"status_code": 401}},
            "unexpected status 401 Unauthorized: synthetic-secret", "HTTP 401", "token_invalidated",
            "Your access token has been invalidated", "refresh_token_revoked", "refresh_token_reused",
            "Your refresh token has already been used", "Please sign in again", "not logged in",
        ]
        temporary = [
            {"code": -32603}, {"data": {"statusCode": 429}}, "HTTP 403", "HTTP 500",
            "HTTP 407 Proxy Authentication Required", "request timed out after 401 ms", "HTTP 4012",
            "HTTP 407 Authentication Required", {"data": {"statusCode": 407}, "message": "Unauthorized"},
            "Proxy error: Unauthorized", "Connection invalidated",
            "network error refreshing token", None,
        ]
        for errors, code in ((denied, "login_required"), (temporary, "quota_unavailable")):
            for error in errors:
                if isinstance(error, str):
                    error = {"message": error}
                line = json.dumps({"id": 2, "error": error}).encode() + b"\n"
                stream = io.BytesIO(b'{"id":1,"error":{"code":401}}\n' + line)
                with self.subTest(error=error):
                    with self.assertRaises(AccountError) as raised:
                        codex._result(SimpleNamespace(stdout=stream), 2)
                    self.assertEqual(str(raised.exception), code)

    def test_manual_failure_preserves_rotation_and_cached_quota(self):
        self.home.mkdir()
        live = self.home / "auth.json"
        live.write_bytes(LOGIN)
        ident = self.service.handle(dict(action="capture"))["accounts"][0]["id"]
        self.service.store.update_quota(ident, dict(primary=dict(windowDurationMins=300, usedPercent=30)))
        script = FAKE_CLI.replace("result=dict(rateLimitsByLimitId=dict(codex=limits))",
                                  "error=dict(code=-32603, message='HTTP 503 synthetic-secret')")
        with patch.object(codex, "codex_executable", return_value="mock"), self._cli(script) as process:
            state = self.service.handle(dict(action="refresh"))
            self.assertEqual(state["refreshFailed"], 1)
            row, = state["accounts"]
            self.assertEqual(row["quotaError"], "quota_unavailable")
            self.assertFalse(row["needsLogin"] or row["refreshing"])
            self.assertTrue(row["failed"] and row["stale"])
            self.assertEqual(row["five"], 70)
            self.assertNotIn("synthetic", json.dumps(state))
            self.assertEqual(self._poll(), [row])
            self.assertEqual(process.call_count, 1)
        updated = LOGIN.replace(b"synthetic-access", b"synthetic-refreshed")
        self.assertEqual(live.read_bytes(), updated)
        self.assertEqual(self.service.store.profile_state(ident), (updated, updated))

    def test_rejected_login_blocks_retries_and_switch_until_replaced(self):
        ident = self.service.store.import_login(LOGIN)["importedID"]
        token = self.service.handle(dict(action="review", id=ident))["review"]["confirmation"]
        script = FAKE_CLI.replace("result=dict(rateLimitsByLimitId=dict(codex=limits))",
                                  "error=dict(code=-32603, message='401 Unauthorized synthetic-secret')")
        with patch.object(codex, "codex_executable", return_value="mock"), self._cli(script) as process:
            state = self.service.handle(dict(action="refresh"))
            self.assertEqual(state["refreshFailed"], 1)
            self.assertNotIn("synthetic", json.dumps(state))
            row, = state["accounts"]
            self.assertEqual(row["quotaError"], "login_required")
            self.assertTrue(row["stale"] and row["failed"] and row["needsLogin"])
            self.assertFalse(row["refreshing"])
            with self.assertRaisesRegex(AccountError, "login_required"):
                self.service.handle(dict(action="switch", id=ident, confirmation=token))
            with self.assertRaisesRegex(AccountError, "login_required"):
                self.service.handle(dict(action="review", id=ident))
            path = self.service.store.files / ident / "auth.json"
            path.write_bytes(path.read_bytes() + b"\n")
            self.service.next_read.clear()
            self.assertEqual(self._poll("all"), [row])
            self.assertEqual(self.service.handle(dict(action="refresh")), state)
            self.assertEqual(process.call_count, 1)
        self.assertFalse(self.home.exists())
        self.service.store.import_login(LOGIN.replace(b"demo-account", b"second"))
        with patch.object(codex, "codex_executable", return_value="mock"), self._cli(FAKE_CLI) as process:
            partial = self.service.handle(dict(action="refresh"))
            self.assertEqual(partial["refreshFailed"], 1)
            self.assertFalse(partial["accounts"][1]["failed"])
            self.assertEqual(process.call_count, 1)
            path.write_bytes(LOGIN.replace(b"synthetic-access", b"corrected"))
            self.assertIsNone(self.service.handle(dict(action="list"))["accounts"][0]["quotaError"])
            self.assertTrue(self._poll("all")[0]["refreshing"])
            self.assertEqual(self._settled()[0]["five"], 75)
            self.assertEqual(process.call_count, 2)

    def test_targeted_login_checks_identity_and_does_not_activate(self):
        self.home.mkdir()
        live = self.home / "auth.json"
        live.write_bytes(LOGIN)
        ident = self.service.handle(dict(action="capture"))["accounts"][0]["id"]
        saved = self.service.store.files / ident / "auth.json"
        with patch.object(codex, "codex_executable", return_value="mock"):
            with patch.object(codex, "_quota", side_effect=AccountError("login_required")):
                self.assertTrue(self.service.handle(dict(action="refresh"))["accounts"][0]["needsLogin"])
            for script, outcome in ((FAKE_CLI.replace("demo-account", "another"), "failed"),
                                    (FAKE_CLI.replace("synthetic-access", "new-login"), "complete")):
                with self._cli(script):
                    result = self.service.handle(dict(action="login", id=ident))
                    if result["login"] == "pending":
                        self.service.login[0].wait(timeout=5)
                        result = self.service.handle(dict(action="loginStatus"))
                self.assertEqual(result["login"], outcome)
                row, = result["accounts"]
                self.assertEqual(row["id"], ident)
                self.assertEqual(live.read_bytes(), LOGIN)
                if outcome == "failed":
                    self.assertTrue(row["needsLogin"])
                    self.assertEqual(saved.read_bytes(), LOGIN)
                else:
                    self.assertTrue(row["needsActivation"])
                    self.assertFalse(row["needsLogin"] or row["active"])
                    self.assertIn(b"new-login", saved.read_bytes())
            token = self.service.handle(dict(action="review", id=ident))["review"]["confirmation"]
            current = self.service.handle(dict(action="switch", id=ident, confirmation=token))["accounts"][0]
            self.assertTrue(current["active"])
            self.assertFalse(current.get("needsActivation"))
            self.assertEqual(live.read_bytes(), saved.read_bytes())

    def test_late_failure_or_rotation_cannot_replace_a_live_login(self):
        self.home.mkdir()
        live = self.home / "auth.json"
        live.write_bytes(LOGIN)
        ident = self.service.handle(dict(action="capture"))["accounts"][0]["id"]
        limits = dict(primary=dict(windowDurationMins=300, usedPercent=10))
        def late(_, auth, proxy):
            # Another client replaces the credential while the CLI is running.
            live.write_bytes(auth.replace(b"synthetic-", b"synthetic-new-"))
            if auth == LOGIN:
                raise AccountError("login_required")
            return limits, auth.replace(b"synthetic-access", b"late-rotation")
        with patch.object(codex, "codex_executable", return_value="mock"), \
             patch.object(codex, "_quota", side_effect=late):
            for _ in range(2):
                self.assertTrue(self._poll()[0]["refreshing"])
                row, = self._settled()
                self.assertFalse(row["failed"] or row["needsLogin"])
                self.assertNotIn("five", row)
                self.assertNotIn(ident, self.service.next_read)
        self.assertEqual(live.read_bytes(), LOGIN.replace(b"synthetic-", b"synthetic-new-new-"))
        self.assertEqual(self.service.store.profile_state(ident)[1], LOGIN)

    def test_changed_live_login_clears_block_and_repairs_the_saved_copy(self):
        self.home.mkdir()
        live = self.home / "auth.json"
        live.write_bytes(LOGIN)
        ident = self.service.handle(dict(action="capture"))["accounts"][0]["id"]
        replacement = LOGIN.replace(b"synthetic-access", b"another-login")
        limits = dict(primary=dict(windowDurationMins=300, usedPercent=10))
        with patch.object(codex, "codex_executable", return_value="mock"), \
             patch.object(codex, "_quota", side_effect=[AccountError("login_required"), (limits, replacement)]):
            self._poll()
            self.assertTrue(self._settled()[0]["needsLogin"])
            self.assertTrue(self.service.handle(dict(action="capture"))["accounts"][0]["needsLogin"])
            live.write_bytes(replacement)
            self.assertFalse(self.service.handle(dict(action="list"))["accounts"][0]["failed"])
            self.assertTrue(self._poll()[0]["refreshing"])
            self.assertEqual(self._settled()[0]["five"], 90)
        self.assertEqual(self.service.store.profile_state(ident), (replacement, replacement))

    def test_visible_account_then_all_dedup_and_stale_failure(self):
        self.home.mkdir()
        (self.home / "auth.json").write_bytes(LOGIN)
        self.service.handle(dict(action="capture"))
        self.service.store.import_login(LOGIN.replace(b"demo-account", b"second"))
        self.service.handle(dict(action="save", baseURL="https://test.invalid", key="not-real"))
        limits = dict(primary=dict(windowDurationMins=300, usedPercent=40))
        with patch.object(codex, 'codex_executable', return_value='mock'), \
             patch.object(codex, '_quota', side_effect=lambda _, auth, proxy: (limits, auth)) as quota:
            first = self._poll()
            self.assertEqual([a.get("refreshing", False) for a in first], [True, False, False])
            self.assertEqual(self._settled()[0]["five"], 60)
            self.assertEqual(quota.call_count, 1)
            self._poll("all")
            self._poll("all")
            rows = self._settled()
            self.assertEqual(quota.call_count, 2)
            self.assertFalse(rows[1]["stale"])
            self.assertNotIn("fetchedAt", rows[2])
            when = rows[1]["fetchedAt"]
            quota.side_effect = OSError("unavailable")
            self.service.next_read.clear()
            self._poll("all")
            self._poll("active")
            rows = self._settled()
            self.assertEqual(quota.call_count, 4)
            self.assertTrue(rows[1]["stale"] and rows[1]["failed"])
            self.assertEqual(rows[1]["fetchedAt"], when)
            self.assertEqual(rows[1]["five"], 60)
            self.assertFalse(self._poll("all")[1]["refreshing"])
            self.assertEqual(quota.call_count, 4)
            quota.side_effect = lambda _, auth, proxy: (limits, auth)
            self.service.next_read.clear()
            self._poll("all")
            renewed = self._settled()
            self.assertFalse(any(row.get("failed") or row.get("stale") for row in renewed))
            self.assertEqual(quota.call_count, 6)

    def test_codex_bucket_selection(self):
        five = dict(usedPercent=20, windowDurationMins=300, resetsAt=3000000000)
        week = dict(usedPercent=61, durationMinutes=10080, resetsAt=3000000080)
        main = dict(limitId="codex", primary=five)
        legacy = dict(secondary=week)
        foreign = dict(limitId="another-model", primary=five)
        def pick(named, fallback):
            return codex._codex_limits(dict(rateLimitsByLimitId=dict(codex=named), rateLimits=fallback))
        self.assertIs(pick(main, legacy), main)
        self.assertEqual(pick(main, dict(legacy, planType="prolite")), dict(main, planType="prolite"))
        self.assertIs(pick(main, dict(foreign, planType="plus")), main)
        self.assertEqual(pick(dict(main, planType="pro"), dict(legacy, planType="plus"))["planType"], "pro")
        for unusable in (None, True, foreign, dict(planType="plus"),
                         dict(primary=dict(five, resetsAt=0)), dict(primary=dict(five, usedPercent=-1)),
                         dict(secondary=dict(week, durationMinutes=60))):
            self.assertIs(pick(unusable, legacy), legacy)
            with self.assertRaisesRegex(AccountError, "quota_unavailable"):
                pick(unusable, foreign)

    def test_missing_plan_uses_only_the_same_cli_chatgpt_account(self):
        for account, expected in ((dict(type="chatgpt", planType="pro_lite"), "prolite"),
                                  (dict(type="apiKey", planType="pro"), None),
                                  (None, None)):
            extra = """
    request = json.loads(input())
    assert request == dict(id=3, method='account/read', params=dict(refreshToken=False))
    print(json.dumps(dict(id=3,result=dict(account=%r))),flush=True)
""" % account
            script = FAKE_CLI.replace("planType='plus'", "planType=None").replace("    time.sleep(10)", extra)
            popen = subprocess.Popen
            def fake(command, **kwargs):
                return popen([sys.executable, "-c", script, *command[1:]], **kwargs)
            with self.subTest(account=account), patch.object(subprocess, "Popen", side_effect=fake):
                limits, _ = codex._quota("mock-codex", LOGIN)
                self.assertEqual(limits.get("planType"), expected)
                self.assertEqual(limits["primary"]["usedPercent"], 25)

    def test_reopen_reset_and_corrected_login(self):
        self.home.mkdir()
        (self.home / "auth.json").write_bytes(LOGIN)
        saved = self.service.handle(dict(action="capture"))
        self.assertNotIn("importedID", saved)
        ident = saved["accounts"][0]["id"]
        request = dict(action="pollQuota", scope="active", opened=True)
        expired = dict(primary=dict(usedPercent=85, windowDurationMins=300, resetsAt=1))
        with patch.object(codex, "codex_executable", return_value="mock"), \
             patch.object(codex, "_quota", return_value=(expired, LOGIN)) as quota:
            self.service.handle(request)
            self._settled()
            self.assertFalse(self.service.handle(request)["accounts"][0]["refreshing"])
            self.service.next_read[ident] -= 7
            self.assertFalse(self._poll()[0]["refreshing"])
            self.assertTrue(self.service.handle(request)["accounts"][0]["refreshing"])
            self._settled()
            self.assertEqual(quota.call_count, 2)

            future = int(time.time()) + 100
            self.service.store.update_quota(ident, dict(primary=dict(expired["primary"], resetsAt=future)))
            quota.side_effect = OSError("temporary failure")
            with patch.object(time, "time", return_value=future + 1):
                self.assertTrue(self._poll()[0]["refreshing"])
            self.assertTrue(self._settled()[0]["failed"])
            self.assertFalse(self.service.handle(request)["accounts"][0]["refreshing"])
            self.service.handle(dict(action="capture"))
            quota.side_effect = None
            self.assertTrue(self.service.handle(request)["accounts"][0]["refreshing"])
            self.assertFalse(self._settled()[0]["failed"])
            self.assertEqual(quota.call_count, 4)

    def test_slow_read_does_not_block_switch_or_restore_removed_account(self):
        one = self.service.store.import_login(LOGIN)["accounts"][0]["id"]
        two = self.service.store.import_login(LOGIN.replace(b"demo-account", b"second"))["accounts"][1]["id"]
        started, finish = threading.Event(), threading.Event()

        def reader(_, auth, proxy):
            if auth == LOGIN:
                started.set()
                if not finish.wait(timeout=5):
                    raise OSError("timeout")
            return dict(primary=dict(windowDurationMins=300, usedPercent=5)), auth

        with patch.object(codex, 'codex_executable', return_value='mock'), \
             patch.object(codex, '_quota', side_effect=reader) as quota:
            try:
                self._poll("all")
                self.assertTrue(started.wait(timeout=2))
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    result = self.service.handle(dict(action="list"))["accounts"]
                    if not result[1]["refreshing"]:
                        break
                    time.sleep(0.005)
                self.assertTrue(result[0]["refreshing"])
                self.assertEqual(result[1]["five"], 95)
                token = self.service.handle(dict(action="review", id=two))["review"]["confirmation"]
                self.service.handle(dict(action="switch", id=two, confirmation=token))
                removal = self.service.handle(dict(action="reviewRemove", id=one))["review"]
                self.service.handle(dict(action="remove", id=one, confirmation=removal["confirmation"]))
            finally:
                finish.set()
            rows = self._settled()
            self.assertEqual([a["id"] for a in rows], [two])
            self.assertEqual(quota.call_count, 2)
            self.assertNotIn(one.encode(), self.service.store.usage.read_bytes())

    def test_remove_rejected_active_profile_cancels_targeted_relogin(self):
        self.home.mkdir()
        live = self.home / "auth.json"
        live.write_bytes(LOGIN)
        ident = self.service.handle(dict(action="capture"))["accounts"][0]["id"]
        with patch.object(codex, "codex_executable", return_value="mock"), \
             patch.object(codex, "_quota", side_effect=AccountError("login_required")), \
             self._cli("import time; time.sleep(30)"):
            row, = self.service.handle(dict(action="refresh"))["accounts"]
            self.assertTrue(row["needsLogin"] and row["canRemove"])
            self.assertEqual(self.service.handle(dict(action="login", id=ident))["login"], "pending")
            process, folder, _ = self.service.login
            review = self.service.handle(dict(action="reviewRemove", id=ident))["review"]
            result = self.service.handle(dict(action="remove", id=ident, confirmation=review["confirmation"]))
        self.assertFalse(result["accounts"])
        self.assertNotIn(ident, self.service.failures)
        self.assertNotIn(ident, self.service.next_read)
        self.assertIsNotNone(process.poll())
        self.assertFalse(Path(folder.name).exists())
        self.assertEqual(self.service.handle(dict(action="loginStatus"))["login"], "failed")
        self.assertEqual(live.read_bytes(), LOGIN)

    def test_cancel_and_shutdown(self):
        def fake(binary, home, login, system_proxy):
            return subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], cwd=home)
        with patch.object(codex, 'codex_executable', return_value='mock'), patch.object(codex, '_start', fake):
            for close in (False, True):
                self.assertEqual(self.service.handle(dict(action='login'))['login'], 'pending')
                process, folder, _ = self.service.login
                if close:
                    self.service.close()
                else:
                    self.service.handle(dict(action='cancelLogin'))
                self.assertIsNotNone(process.poll())
                self.assertFalse(Path(folder.name).exists())
                self.assertFalse(self.home.exists())

    def test_missing_executable_and_invalid_actions(self):
        with patch.dict(os.environ, CODEX_CLI_PATH='relative/program'):
            with self.assertRaisesRegex(AccountError, 'cli_missing'):
                self.service.handle(dict(action='login'))
            self.service.store.import_login(LOGIN)
            with self.assertRaisesRegex(AccountError, 'cli_missing'):
                self.service.handle(dict(action='refresh'))
            row, = self.service.handle(dict(action="list"))["accounts"]
            self.assertEqual(row["quotaError"], "cli_missing")
            self.assertTrue(row["failed"] and not row["needsLogin"])
            with self.assertRaisesRegex(AccountError, 'missing'):
                self.service.handle(dict(action="login", id="missing"))
            for request in (None, {'action': 'login', 'executable': 'untrusted'}, {'action': 'run'},
                            {'action':'login','id':None}, {'action':'loginStatus','id':'bad'},
                            {'action':'pollQuota','scope':'active','opened':'yes'},
                            {'action':'pollQuota','scope':'unsupported'}, {'action':'pollQuota'}):
                with self.assertRaisesRegex(AccountError, 'invalid_request'):
                    self.service.handle(request)

    def test_authenticated_json_only_and_no_secret_egress(self):
        with patch.object(app, 'DATA', self.service.store.base.parent), \
             patch.dict(os.environ, CODEX_HOME=str(self.home)), app.Dashboard() as server:
            origin = 'http://' + server.expected_host
            headers = {'Origin': origin, 'Content-Type': 'application/json',
                       'Authorization': 'Bearer ' + server.token}
            thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
            thread.start()
            def post(payload, expected=200, path='/api/accounts', **overrides):
                request = Request(origin + path, data=json.dumps(payload).encode(),
                                  headers={**headers, **overrides})
                try:
                    response = app.OPENER.open(request, timeout=5)
                except HTTPError as error:
                    response = error
                with response:
                    self.assertEqual(response.code, expected)
                    self.assertEqual(response.headers['Cache-Control'], 'no-store')
                    content = response.read()
                    self.assertNotIn(b'example-private-key', content)
                    return json.loads(content) if expected == 200 else content
            try:
                data = dict(action='save', baseURL='https://api.example.invalid/v1', key='example-private-key')
                for override in ({'Origin': ''}, {'Origin':'https://foreign.invalid'}, {'Authorization':''},
                                 {'Content-Type':'text/plain'}, {'Host':'127.0.0.1:1'}):
                    post(data, 403, **override)
                post(data, 403, '/api/accounts?x=1')
                post({'action':'save', 'key':'x'*35000}, 400)
                self.assertFalse(server.accounts.store.registry.exists())
                profile = post(data)['accounts'][0]
                self.assertNotIn('baseURL', profile)
                pid = profile['id']
                self.assertEqual(post(dict(action='details', id=pid))['details']['baseURL'], data['baseURL'])
                post(dict(action='switch', id=pid, confirmation='wrong'), 400)
                self.assertFalse(self.home.exists())
                ident = server.accounts.store.import_login(LOGIN)["importedID"]
                with patch.object(codex, "codex_executable", return_value="mock"), \
                     patch.object(codex, "_quota", side_effect=AccountError("login_required")):
                    state = post(dict(action="refresh"))
                    self.assertTrue(state["accounts"][1]["needsLogin"])
                    self.assertNotIn("synthetic", json.dumps(state))
                    self.assertEqual(post(dict(action="review", id=ident), 400), b"login_required")
                    self.assertEqual(post(dict(action="remove", id=ident), 400), b"confirmation")
                    review = post(dict(action="reviewRemove", id=ident))["review"]
                    self.assertEqual(review["kind"], "account")
                    result = post(dict(action="remove", id=ident, confirmation=review["confirmation"]))
                    self.assertEqual([a["id"] for a in result["accounts"]], [pid])
                with patch.object(server.accounts, 'handle', side_effect=ValueError('example-private-key')):
                    self.assertEqual(post({}, 500), b'storage')
            finally:
                server.shutdown()
                thread.join(timeout=2)

"""Exercise Aster only in disposable paths with synthetic credentials."""
import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import desktop_accounts as profiles
from desktop_accounts import AccountError, DesktopAccounts
from codex_attribution import public_account_key


def login(account, value="test-access"):
    return json.dumps({"tokens": {"account_id": account, "access_token": value}}).encode()


class DesktopAccountTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.root = Path(sandbox.name)
        self.data = self.root / "Aster"
        self.home = self.root / "Codex Home"
        self.home.mkdir()
        self.auth, self.config = self.home / "auth.json", self.home / "config.toml"
        self.store = DesktopAccounts(self.data, self.home)

    def call(self, action, **params):
        return self.store.handle(dict(action=action, **params))

    def api(self, key="fixture-key", **params):
        args = dict(baseURL="https://example.test/v1/responses/", name="Studio", key=key)
        args.update(params)
        return self.call("save", **args)["accounts"][-1]["id"]

    def activate(self, pid):
        review = self.call("review", id=pid)["review"]
        return self.call("switch", id=pid, confirmation=review["confirmation"])

    def test_rename_saved_subscription_keeps_active_login(self):
        self.auth.write_bytes(login("acct-test"))
        pid = self.call("capture")["accounts"][0]["id"]
        row = self.call("rename", id=pid, name="工作")["accounts"][0]
        self.assertTrue(row["active"])
        self.assertEqual(row["label"], "工作")
        self.assertEqual(self.auth.read_bytes(), login("acct-test"))
        for invalid in ["", " ", "sk-sensitive", "abc@example.invalid"]:
            with self.assertRaisesRegex(AccountError, "invalid_name"):
                self.call("rename", id=pid, name=invalid)
        with self.assertRaisesRegex(AccountError, "unsupported"):
            self.call("rename", id=self.api(), name="Lab")

    def test_key_binding_and_details(self):
        one = self.api()
        two = self.api("second-test-key")
        self.assertNotEqual(one, two)
        result = self.call("details", id=one)
        self.assertEqual(result["details"]["baseURL"], "https://example.test/v1")
        self.assertNotIn("fixture-key", json.dumps(result))
        self.assertNotIn("fixture-key", self.store.registry.read_text(encoding="utf-8"))
        self.assertNotIn("example.test", json.dumps(self.call("list")))
        self.assertFalse(self.config.exists())
        self.api("", id=one, name="New name")
        with self.assertRaisesRegex(AccountError, "key_required"):
            self.api("", id=one, baseURL="https://elsewhere.test")
        self.api("changed-key", id=one, baseURL="https://elsewhere.test")
        secret = self.store.files / one / "api-key"
        if os.name != "nt":
            self.assertEqual(secret.stat().st_mode & 0o777, 0o600)
        secret.write_bytes(b'{"baseURL":"https://example.test/v1","token":"stale"}')
        with self.assertRaisesRegex(AccountError, "key_required"):
            self.call("review", id=one)
        self.call("remove", id=one)
        self.assertFalse(secret.exists())

    def test_reject_invalid_inputs(self):
        for url in ("file:///etc", "http://example.test", "http://127.0.0.1.invalid",
                    "https://user:pass@example.test", "https://example.test/?key=test",
                    "https://localhost:65536", "https://[::1]example.test", "https://a.test/../b",
                    "https://a.test/%2e%2e/b", "https://x/v1/chat/completions"):
            with self.subTest(url=url), self.assertRaisesRegex(AccountError, "invalid_url"):
                self.api(baseURL=url)
        for field, value in (("name", "sk-test"), ("model", 'model"\nother = 1'), ("key", "bad key")):
            with self.subTest(field=field), self.assertRaises(AccountError):
                self.api(**{field: value})
        with self.assertRaisesRegex(AccountError, "invalid_request"):
            self.call("capture", path=str(self.root / "arbitrary"))
        with self.assertRaisesRegex(AccountError, "no_login"):
            self.call("capture")
        self.assertFalse(self.data.exists())

    def test_api_to_api_and_restore_after_restart(self):
        one = self.api(model="studio/demo", baseURL="http://127.0.0.1:8888/v1")
        two = self.api("second-key")
        self.assertTrue(self.activate(one)["canRestore"])
        self.assertIn(b'model = "studio/demo"', self.config.read_bytes())
        self.assertIn(b'wire_api = "responses"', self.config.read_bytes())
        self.assertIn(b'requires_openai_auth = false', self.config.read_bytes())
        self.assertFalse(self.auth.exists())
        self.store = DesktopAccounts(self.data, self.home)
        with self.assertRaisesRegex(AccountError, "active"):
            self.call("remove", id=one)
        with self.assertRaisesRegex(AccountError, "active"):
            self.api(id=one)
        self.activate(two)
        text = self.config.read_bytes()
        self.assertIn(b"second-key", text)
        self.assertNotIn(b"fixture-key", text)
        self.assertNotIn(b"studio/demo", text)
        self.assertFalse(self.activate("restore")["canRestore"])
        self.assertFalse(self.auth.exists() or self.config.exists())

    def test_subscription_backup_rotation_and_quotas(self):
        first = login("acct-first")
        second = login("acct-second")
        self.auth.write_bytes(first)
        one = self.call("capture", name="First")["accounts"][0]["id"]
        imported = self.store.import_login(second, "Second")
        self.assertTrue(imported["accounts"][0]["active"])
        self.assertNotIn("acct-first", json.dumps(imported))
        self.assertNotIn("test-access", json.dumps(imported))
        two = imported["accounts"][1]["id"]
        self.activate(two)
        self.assertEqual(self.auth.read_bytes(), second)
        updated = login("acct-second", "rotated")
        self.store.refresh_auth(two, second, updated)
        self.assertEqual(self.auth.read_bytes(), updated)
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.store.refresh_auth(two, second, first)
        self.store.update_quota(two, dict(
            primary=dict(usedPercent=7, windowDurationMins=300, resetsAt=3000000000),
            secondary=dict(usedPercent=35, windowDurationMins=10080, resetsAt=3000050000),
            planType="plus"))
        active = self.call("list")["accounts"][1]
        self.assertEqual((active["five"], active["week"], active["plan"]), (93, 65, "Plus"))
        self.assertIn(b"fiveHourRemainingPercent", self.store.usage.read_bytes())
        self.activate(one)
        self.assertEqual(self.store.profile_auth(two), updated)
        self.assertEqual(self.auth.read_bytes(), first)
        self.call("remove", id=two)
        self.assertNotIn(two.encode(), self.store.usage.read_bytes())

    def test_refresh_during_review_and_expired_window(self):
        one = self.store.import_login(login("acct-test"))["accounts"][0]["id"]
        request = self.call("review", id=one)["review"]
        active = self.call("list")["accounts"][0]
        self.assertEqual(active["usageKey"], public_account_key("acct:acct-test"))
        self.assertIsNone(active["fetchedAt"])
        self.store.update_quota(one, dict(primary=dict(usedPercent=31, windowDurationMins=300, resetsAt=1),
            secondary=dict(usedPercent=40, durationMinutes=10085, resetsAt=3000000000), planType="plus"))
        active = self.call("switch", id=one, confirmation=request["confirmation"])["accounts"][0]
        self.assertTrue(active["active"])
        self.assertTrue(active["stale"])
        self.assertNotIn("five", active)
        self.assertGreater(active["fetchedAt"], 0)
        self.assertEqual(active["week"], 60)
        self.assertEqual(active["plan"], "Plus")
        with self.assertRaisesRegex(AccountError, "quota_unavailable"):
            self.store.update_quota(one, {})
        self.store = DesktopAccounts(self.data, self.home)
        self.assertEqual(self.call("list")["accounts"][0], active)

    def test_distinct_members_of_shared_workspace(self):
        def member(name):
            claims = json.dumps({"sub": name}).encode()
            payload = base64.urlsafe_b64encode(claims).decode().rstrip("=")
            return json.dumps({"tokens": {"account_id": "acct-shared", "access_token": "demo",
                                          "id_token": "demo." + payload + ".demo"}}).encode()

        one = self.store.import_login(member("first"))["accounts"][0]["id"]
        two = self.store.import_login(member("second"))["accounts"][1]["id"]
        self.assertNotEqual(one, two)
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.store.refresh_auth(one, member("first"), member("second"))

    def test_rotation_of_uncaptured_login_survives_restore(self):
        self.auth.write_bytes(login("acct-already-signed-in"))
        self.activate(self.api())
        refreshed = login("acct-already-signed-in", "refreshed")
        self.auth.write_bytes(refreshed)
        self.activate("restore")
        self.assertEqual(self.auth.read_bytes(), refreshed)

    @unittest.skipUnless(profiles._tomllib, "Needs a compatible TOML reader")
    def test_restore_external_provider_and_account_backend(self):
        source = (b'model_provider = "previous"\nmodel="test"\nreview_model="test"\n'
                  b'cli_auth_credentials_store="keyring"\n[model_providers.previous]\nname="private"\n')
        self.config.write_bytes(source)
        new = self.store.import_login(login("acct-new"))["accounts"][0]["id"]
        self.activate(self.api(model="fixture"))
        self.activate(new)
        self.assertIn(b'model_provider = "openai"', self.config.read_bytes())
        self.assertIn(b'cli_auth_credentials_store = "file"', self.config.read_bytes())
        self.activate("restore")
        self.assertEqual(self.config.read_bytes(), source)
        self.assertFalse(self.auth.exists())

    def test_one_time_confirmation_and_external_edits(self):
        pid = self.api()
        review = self.call("review", id=pid)["review"]
        self.assertNotIn("fixture-key", json.dumps(review))
        token = review["confirmation"]
        self.auth.write_bytes(login("acct-new"))
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.call("switch", id=pid, confirmation=token)
        self.assertFalse(self.config.exists())
        with self.assertRaisesRegex(AccountError, "confirmation"):
            self.call("switch", id=pid, confirmation=token)
        token = self.call("review", id=pid)["review"]["confirmation"]
        with patch("desktop_accounts.time.monotonic", return_value=1e18):
            with self.assertRaisesRegex(AccountError, "confirmation"):
                self.call("switch", id=pid, confirmation=token)
        self.activate(pid)
        self.config.write_bytes(self.config.read_bytes() + b"request_max_retries=2\n")
        with self.assertRaisesRegex(AccountError, "conflict|python_required"):
            self.call("review", id="restore")

    def test_write_failure_rolls_back_auth_config_and_profile(self):
        self.auth.write_bytes(login("acct-primary"))
        other = self.store.import_login(login("acct-other"))["accounts"][0]["id"]
        self.activate(self.api())
        before = {path: path.read_bytes() for path in
                  (self.config, self.auth, self.store.registry, self.store.activation)}
        replace = profiles._replace

        def fail(path, data):
            if path == self.store.registry:
                raise OSError("simulated full disk")
            replace(path, data)

        with patch("desktop_accounts._replace", side_effect=fail), self.assertRaisesRegex(AccountError, "storage"):
            self.activate(other)
        for path, contents in before.items():
            self.assertEqual(path.read_bytes(), contents)

    def test_no_arbitrary_files_or_profile_substitution(self):
        target = self.store.import_login(login("acct-target"))["accounts"][0]["id"]
        secret = self.store.files / target / "auth.json"
        secret.write_bytes(login("acct-wrong"))
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.activate(target)
        without_access = b'{"tokens":{"account_id":"acct-invalid"}}'
        with self.assertRaisesRegex(AccountError, "no_login"):
            self.store.import_login(without_access)
        with self.assertRaisesRegex(AccountError, "missing"):
            self.call("remove", id="../../unrelated")
        self.assertFalse(self.auth.exists())

    @unittest.skipIf(os.name == "nt", "Windows symlinks need optional system privileges")
    def test_reject_symlinks(self):
        target = self.api()
        other = self.root / "unchanged"
        other.write_bytes(b"")
        self.config.symlink_to(other)
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.activate(target)
        self.assertEqual(other.read_bytes(), b"")

    def test_existing_config(self):
        original = b'model = "gpt-5" # original\r\n[tui]\r\nnotifications = true\r\n'
        self.config.write_bytes(original)
        pid = self.api(model="fixture")
        with patch("desktop_accounts._tomllib", None), self.assertRaisesRegex(AccountError, "python_required"):
            self.activate(pid)
        self.assertEqual(self.config.read_bytes(), original)
        if not profiles._tomllib:
            return
        self.activate(pid)
        self.assertIn(b'model = "fixture"', self.config.read_bytes())
        self.activate("restore")
        self.assertEqual(self.config.read_bytes(), original)
        self.activate(pid)
        self.config.write_bytes(self.config.read_bytes().replace(b"notifications = true", b"notifications = false"))
        self.activate("restore")
        self.assertEqual(self.config.read_bytes(), original.replace(b"true", b"false"))


if __name__ == "__main__":
    unittest.main()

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

    def remove(self, pid):
        review = self.call("reviewRemove", id=pid)["review"]
        return self.call("remove", id=pid, confirmation=review["confirmation"])

    def test_remove_requires_one_time_review_for_this_profile_and_operation(self):
        api = self.api()
        account = self.store.import_login(login("first"))["importedID"]
        secret = self.store.files / api / "api-key"
        review = self.call("reviewRemove", id=api)["review"]
        self.assertEqual((review["id"], review["kind"], review["active"]), (api, "api", False))
        self.assertFalse(review["restartDesktop"])
        self.assertNotIn("fixture-key", json.dumps(review))
        self.assertNotIn("example.test", json.dumps(review))
        with self.assertRaisesRegex(AccountError, "confirmation"):
            self.call("remove", id=account, confirmation=review["confirmation"])
        with self.assertRaisesRegex(AccountError, "confirmation"):
            self.call("remove", id=api, confirmation=review["confirmation"])
        switch = self.call("review", id=api)["review"]
        with self.assertRaisesRegex(AccountError, "confirmation"):
            self.call("remove", id=api, confirmation=switch["confirmation"])
        remove = self.call("reviewRemove", id=api)["review"]
        with self.assertRaisesRegex(AccountError, "confirmation"):
            self.call("switch", id=api, confirmation=remove["confirmation"])
        remove = self.call("reviewRemove", id=api)["review"]
        with patch("desktop_accounts.time.monotonic", return_value=1e18):
            with self.assertRaisesRegex(AccountError, "confirmation"):
                self.call("remove", id=api, confirmation=remove["confirmation"])
        remove = self.call("reviewRemove", id=api)["review"]
        secret.unlink()
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.call("remove", id=api, confirmation=remove["confirmation"])
        self.assertEqual(len(self.call("list")["accounts"]), 2)
        self.assertEqual(self.remove(api)["accounts"][0]["id"], account)
        (self.store.files / account / "auth.json").unlink()
        self.assertFalse(self.remove(account)["accounts"])
        self.assertFalse(self.auth.exists() or self.config.exists())

    def test_forget_active_subscription_does_not_change_codex_or_other_profiles(self):
        auth = login("first")
        config = b'# personal settings\n'
        self.auth.write_bytes(auth)
        self.config.write_bytes(config)
        first = self.call("capture")["accounts"][0]["id"]
        other = self.store.import_login(login("another"))["importedID"]
        limits = dict(primary=dict(usedPercent=30, durationMinutes=300), planType="plus")
        self.store.update_quota(first, limits)
        self.store.apply_with_restart = lambda commit: self.fail("Local removal restarted Codex")
        review = self.call("reviewRemove", id=first)["review"]
        self.assertEqual((review["active"], review["restartDesktop"], review["kind"]), (True, False, "account"))
        self.assertTrue((self.store.files / first / "auth.json").exists())
        self.store.update_quota(other, limits)
        row, = self.call("remove", id=first, confirmation=review["confirmation"])["accounts"]
        self.assertEqual((row["id"], row["five"], row["plan"]), (other, 70, "Plus"))
        self.assertFalse(row["active"])
        self.assertFalse((self.store.files / first / "auth.json").exists())
        for path in (self.store.registry, self.store.usage, self.store.plans):
            self.assertNotIn(first.encode(), path.read_bytes())
        self.assertIsNone(json.loads(self.store.registry.read_bytes())["activeAccountID"])
        self.assertEqual(self.auth.read_bytes(), auth)
        self.assertEqual(self.config.read_bytes(), config)

    def test_remove_rejects_codex_home_aliasing_a_saved_profile(self):
        raw = login("still-live")
        ident = self.store.import_login(raw)["importedID"]
        secret = self.store.files / ident / "auth.json"
        homes = [secret.parent]
        if os.name != "nt":
            alias = self.root / "linked"
            alias.symlink_to(self.store.files, target_is_directory=True)
            homes.append(alias / ident)
        for home in homes:
            self.store = DesktopAccounts(self.data, home)
            with self.subTest(home=home), self.assertRaisesRegex(AccountError, "conflict"):
                self.call("reviewRemove", id=ident)
            self.assertEqual(self.store.auth.read_bytes(), raw)
            self.assertEqual(len(self.call("list")["accounts"]), 1)

    def test_remove_rejects_hard_link_to_live_auth_introduced_after_review(self):
        ident = self.store.import_login(login("first"))["importedID"]
        secret = self.store.files / ident / "auth.json"
        token = self.call("reviewRemove", id=ident)["review"]["confirmation"]
        try:
            os.link(secret, self.auth)
        except OSError:
            self.skipTest("Filesystem does not support hard links")
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.call("remove", id=ident, confirmation=token)
        self.assertEqual(self.auth.read_bytes(), secret.read_bytes())

    def test_forget_switched_login_preserves_an_unrelated_restore(self):
        first, second = login("first"), login("second", "test-other")
        self.auth.write_bytes(first)
        one = self.call("capture")["accounts"][0]["id"]
        two = self.store.import_login(second)["importedID"]
        self.activate(two)
        self.assertTrue(self.remove(two)["canRestore"])
        self.assertEqual(self.auth.read_bytes(), second)
        record = self.store.activation.read_bytes()
        self.assertNotIn(two.encode(), record)
        self.assertNotIn(b"second", record)
        self.assertNotIn(base64.b64encode(second), record)
        self.store = DesktopAccounts(self.data, self.home)
        self.auth.write_bytes(b'{"OPENAI_API_KEY":"manual"}')
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.call("review", id="restore")
        self.auth.write_bytes(login("second", "rotated"))
        recaptured = self.call("capture")["accounts"][-1]
        self.assertTrue(recaptured["active"])
        self.assertNotEqual(recaptured["id"], two)
        rows = self.activate("restore")["accounts"]
        self.assertTrue(rows[0]["active"])
        self.assertEqual(rows[0]["id"], one)
        self.assertEqual(self.auth.read_bytes(), first)

    def test_removing_original_login_scrubs_backup_and_preserves_current_login(self):
        initial = login("forgotten", "prior-credential")
        self.auth.write_bytes(initial)
        one = self.call("capture")["accounts"][0]["id"]
        api = self.api()
        self.activate(api)
        self.assertTrue(self.remove(one)["canRestore"])
        state = self.store.activation.read_bytes()
        self.assertNotIn(b"forgotten\"", state)
        self.assertNotIn(base64.b64encode(initial), state)
        self.assertIsNone(json.loads(state)["auth"])
        self.assertEqual(self.auth.read_bytes(), initial)
        rotated = login("forgotten", "renewed")
        self.auth.write_bytes(rotated)
        self.assertFalse(self.remove(api)["accounts"])
        self.assertEqual(self.auth.read_bytes(), rotated)
        self.assertFalse(self.store.activation.exists() or self.config.exists())

    @unittest.skipUnless(profiles._tomllib, "Needs a compatible TOML reader")
    def test_forget_active_subscription_keeps_config_overlay_reversible(self):
        original = b'model_provider = "prior"\n[model_providers.prior]\nname = "prior"\n'
        self.config.write_bytes(original)
        active = login("first")
        self.auth.write_bytes(active)
        one = self.call("capture")["accounts"][0]["id"]
        self.activate(one)
        applied = self.config.read_bytes()
        self.assertNotEqual(applied, original)
        self.assertTrue(self.remove(one)["canRestore"])
        self.assertEqual(self.auth.read_bytes(), active)
        self.assertEqual(self.config.read_bytes(), applied)
        self.assertIsNone(json.loads(self.store.activation.read_bytes())["auth"])
        self.assertFalse(self.activate("restore")["canRestore"])
        self.assertEqual(self.auth.read_bytes(), active)
        self.assertEqual(self.config.read_bytes(), original)

    def test_applied_api_removal_restores_before_forgetting_even_if_key_is_missing(self):
        original = login("original")
        self.auth.write_bytes(original)
        self.call("capture")
        two = self.store.import_login(login("second"))["importedID"]
        self.activate(two)
        api = self.api()
        self.activate(api)
        (self.store.files / api / "api-key").unlink()
        restarted = []
        def restart(commit):
            restarted.append(True)
            return dict(commit(), desktopStatus="restarted")
        self.store.apply_with_restart = restart
        review = self.call("reviewRemove", id=api)["review"]
        self.assertTrue(review["active"] and review["restartDesktop"])
        self.assertEqual(review["kind"], "api")
        self.assertFalse(restarted)
        self.assertIn(b"fixture-key", self.config.read_bytes())
        result = self.call("remove", id=api, confirmation=review["confirmation"])
        self.assertEqual(restarted, [True])
        self.assertEqual(result["desktopStatus"], "restarted")
        self.assertEqual(len(result["accounts"]), 2)
        self.assertTrue(result["accounts"][0]["active"])
        self.assertEqual(self.auth.read_bytes(), original)
        self.assertFalse(self.config.exists() or result["canRestore"])

    def test_applied_api_removal_blocks_mismatches_before_and_during_restart(self):
        self.auth.write_bytes(login("first"))
        api = self.api()
        self.activate(api)
        secret = self.store.files / api / "api-key"
        config = self.config.read_bytes()
        registry = self.store.registry.read_bytes()
        def interrupted(commit):
            self.config.write_bytes(b"external")
            return commit()
        self.store.apply_with_restart = interrupted
        review = self.call("reviewRemove", id=api)["review"]
        other = b'{"OPENAI_API_KEY":"manual"}'
        self.auth.write_bytes(other)
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.call("remove", id=api, confirmation=review["confirmation"])
        self.assertEqual(self.auth.read_bytes(), other)
        self.assertEqual(self.config.read_bytes(), config)
        self.auth.write_bytes(login("first"))
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.remove(api)
        self.assertEqual(self.config.read_bytes(), b"external")
        self.assertEqual(self.store.registry.read_bytes(), registry)
        self.assertTrue(secret.exists() and self.store.activation.exists())
        self.config.write_bytes(config)
        self.store.activation.unlink()
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.call("reviewRemove", id=api)
        self.assertTrue(secret.exists())
        self.assertEqual(self.config.read_bytes(), config)

    def test_api_removal_rolls_back_config_login_backup_and_secret(self):
        self.auth.write_bytes(login("first"))
        other = self.store.import_login(login("second"))["importedID"]
        self.activate(other)
        api = self.api()
        self.activate(api)
        secret = self.store.files / api / "api-key"
        before = {p: p.read_bytes() for p in
                  (self.config, self.auth, self.store.registry, self.store.activation, secret)}
        original = profiles._replace
        def fail(path, contents):
            if path == self.store.registry:
                raise OSError("simulated write failure")
            original(path, contents)
        with patch.object(profiles, "_replace", side_effect=fail), self.assertRaisesRegex(AccountError, "storage"):
            self.remove(api)
        for path, contents in before.items():
            self.assertEqual(path.read_bytes(), contents)
        self.assertFalse(self.store.usage.exists() or self.store.plans.exists())

    def test_optional_restart_only_wraps_a_verified_switch(self):
        operations = []
        def mock_restart(commit):
            operations.append("confirmed")
            return dict(commit(), desktopStatus="restarted")
        self.store.apply_with_restart = mock_restart
        target = self.api()
        review = self.call("review", id=target)["review"]
        self.assertTrue(review["restartDesktop"])
        self.config.write_text('notify = ["example"]\n')
        with self.assertRaises(AccountError):
            self.call("switch", id=target, confirmation=review["confirmation"])
        self.assertEqual(operations, [])
        self.assertFalse(self.auth.exists())
        if profiles._tomllib:
            result = self.activate(target)
            self.assertEqual(result["desktopStatus"], "restarted")
            self.assertEqual(operations, ["confirmed"])
            self.assertTrue(result["accounts"][0]["active"])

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
        self.remove(one)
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
        with self.assertRaisesRegex(AccountError, "confirmation"):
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
        self.remove(two)
        self.assertNotIn(two.encode(), self.store.usage.read_bytes())

    def test_active_subscription_requires_matching_live_owner(self):
        self.auth.write_bytes(login("first"))
        self.call("capture")
        for other in (login("different"), b'{"OPENAI_API_KEY":"manually-set"}', b'{"tokens":'):
            with self.subTest(other=other):
                self.auth.write_bytes(other)
                row, = self.call("list")["accounts"]
                self.assertFalse(row["active"])
                self.assertTrue(row["canRemove"])
                self.assertEqual(self.auth.read_bytes(), other)
        self.auth.write_bytes(login("first", "rotated"))
        self.assertTrue(self.call("list")["accounts"][0]["active"])

    def test_reauth_keeps_new_login_separate_until_confirmed(self):
        old, new, renewed = (login("first", token) for token in ("old", "new", "renewed"))
        self.auth.write_bytes(old)
        one = self.call("capture", name="Personal")["accounts"][0]["id"]
        imported = self.store.import_login(new, target=one)
        row, = imported["accounts"]
        self.assertEqual(row["label"], "Personal")
        self.assertFalse(row["active"])
        self.assertTrue(row["canRemove"])
        self.assertTrue(row["needsActivation"])
        self.assertNotIn("supersededLogin", json.dumps(imported))
        self.assertNotIn(profiles.login_stamp(old), json.dumps(imported))
        self.assertEqual(self.auth.read_bytes(), old)
        # A new host and a quota rotation must both respect the pending login.
        self.store = DesktopAccounts(self.data, self.home)
        self.auth.write_bytes(old + b"\n")
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.call("capture")
        self.assertEqual(self.store.profile_auth(one), new)
        self.store.refresh_auth(one, new, renewed)
        self.assertEqual(self.auth.read_bytes(), old + b"\n")
        self.assertTrue(self.activate(one)["accounts"][0]["active"])
        self.assertEqual(self.auth.read_bytes(), renewed)
        self.assertTrue(self.activate("restore")["accounts"][0]["active"])
        self.assertEqual(self.auth.read_bytes(), renewed)

    def test_switch_away_and_restore_cannot_undo_reauth_or_live_rotation(self):
        self.auth.write_bytes(login("first"))
        first = self.call("capture")["accounts"][0]["id"]
        second = self.store.import_login(login("second"))["importedID"]
        new = login("first", "new")
        self.store.import_login(new, target=first)
        self.activate(second)
        self.assertEqual(self.store.profile_auth(first), new)
        self.activate("restore")
        self.assertEqual(self.auth.read_bytes(), new)
        self.store.import_login(login("first", "another"), target=first)
        rotated = login("first", "externally-rotated")
        self.auth.write_bytes(rotated)
        self.assertTrue(self.call("list")["accounts"][0]["active"])
        self.assertEqual(self.store.profile_auth(first), rotated)
        self.activate(second)
        self.activate(first)
        self.assertEqual(self.auth.read_bytes(), rotated)

    def test_reauth_rejects_wrong_target_and_late_credential_write(self):
        old, new = login("first"), login("first", "new")
        self.auth.write_bytes(old)
        one = self.call("capture")["accounts"][0]["id"]
        two = self.store.import_login(login("second"))["importedID"]
        saved = self.store.files / one / "auth.json"
        before = self.store.registry.read_bytes()
        for attempted in (login("second", "other"), login("different")):
            with self.assertRaisesRegex(AccountError, "login_failed"):
                self.store.import_login(attempted, target=one)
        self.assertEqual(self.store.registry.read_bytes(), before)
        self.assertEqual(self.store.profile_auth(two), login("second"))
        self.assertEqual(saved.read_bytes(), old)
        previous, expected = self.store.profile_state(one)
        saved.write_bytes(new)
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.store.refresh_auth(one, previous, login("first", "late"), expected)
        self.assertEqual(saved.read_bytes(), new)
        self.assertEqual(self.auth.read_bytes(), old)

    @unittest.skipUnless(profiles._tomllib, "Needs a compatible TOML reader")
    def test_api_current_marker_requires_unchanged_provider(self):
        target = self.api()
        self.activate(target)
        active = self.config.read_bytes()
        hook = b'notify = ["new-notification"]\n'
        self.config.write_bytes(hook + active)
        self.assertTrue(self.call("list")["accounts"][0]["active"])
        for changed in (active.replace(b"fixture-key", b"changed-key"),
                        active.replace(b"example.test", b"other.test"), b""):
            self.config.write_bytes(changed)
            row, = self.call("list")["accounts"]
            self.assertFalse(row["active"])
            self.assertTrue(row["canRemove"])
            with self.assertRaisesRegex(AccountError, "conflict"):
                self.call("reviewRemove", id=target)
        self.config.write_bytes(hook + active)
        self.store.activation.unlink()
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.call("review", id=self.api("another"))
        self.assertEqual(self.config.read_bytes(), hook + active)

    @unittest.skipUnless(profiles._tomllib, "Needs a compatible TOML reader")
    def test_reselect_file_login_when_external_provider_was_restored(self):
        self.auth.write_bytes(login("first"))
        original = b'model_provider = "other"\n[model_providers.other]\nname = "other"\n'
        self.config.write_bytes(original)
        row, = self.call("capture")["accounts"]
        self.assertFalse(row["active"])
        self.assertTrue(self.activate(row["id"])["accounts"][0]["active"])
        self.assertFalse(self.activate("restore")["accounts"][0]["active"])
        self.assertEqual(self.config.read_bytes(), original)
        self.assertTrue(self.activate(row["id"])["accounts"][0]["active"])

    @unittest.skipUnless(profiles._tomllib, "Needs a compatible TOML reader")
    def test_reject_profile_routing_overrides_before_swapping_login(self):
        self.auth.write_bytes(login("first"))
        self.call("capture")
        second = self.store.import_login(login("second"))["importedID"]
        scoped = b'profile = "work"\n[profiles.work]\n'
        for config in (scoped + b'model_provider = "manual"\n',
                       scoped + b'cli_auth_credentials_store = "keyring"\n',
                       b'forced_login_method = "api"\n',
                       scoped + b'forced_login_method = "api"\n',
                       b'chatgpt_base_url = "https://test.invalid/backend-api"\n',
                       scoped + b'chatgpt_base_url = "https://chatgpt.com/backend-api/other"\n',
                       b'openai_base_url = "https://test.invalid/v1"\n',
                       b'[model_providers.openai]\nbase_url = "https://test.invalid/v1"\n'):
            with self.subTest(config=config):
                self.config.write_bytes(config)
                self.assertFalse(self.call("list")["accounts"][0]["active"])
                with self.assertRaisesRegex(AccountError, "conflict"):
                    self.call("review", id=second)
                self.assertEqual(self.auth.read_bytes(), login("first"))
                self.assertEqual(self.config.read_bytes(), config)
                self.assertFalse(self.store.activation.exists())
        for slash in (b"", b"/"):
            self.config.write_bytes(scoped + b'forced_login_method = "chatgpt"\n'
                                    b'chatgpt_base_url = "https://chatgpt.com/backend-api' + slash + b'"\n')
            self.assertTrue(self.call("list")["accounts"][0]["active"])
        self.config.write_bytes(scoped + b'model_provider = "openai"\n')
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.call("review", id=self.api())
        self.assertTrue(self.activate(second)["accounts"][1]["active"])

    def test_detect_intervening_write_during_switch_commit(self):
        self.auth.write_bytes(login("first"))
        self.call("capture")
        second = self.store.import_login(login("second"))["importedID"]
        registry = self.store.registry.read_bytes()
        replace = profiles._replace

        def intervene(path, data):
            replace(path, data)
            if path == self.store.registry and data != registry:
                self.auth.write_bytes(login("external"))

        with patch.object(profiles, "_replace", side_effect=intervene), self.assertRaisesRegex(AccountError, "conflict"):
            self.activate(second)
        self.assertEqual(self.auth.read_bytes(), login("external"))
        self.assertEqual(self.store.registry.read_bytes(), registry)
        self.assertFalse(self.store.activation.exists())
        self.assertFalse(self.call("list")["accounts"][0]["active"])

    def test_plan_labels_are_whitelisted_and_scoped_to_subscriptions(self):
        one = self.store.import_login(login("first"))["importedID"]
        two = self.store.import_login(login("second"))["importedID"]
        api = self.api()
        window = dict(primary=dict(usedPercent=10, durationMinutes=300))
        self.store.update_quota(one, window)
        self.store.plans.write_text(json.dumps([
            dict(profileID=one, value=dict(planType="prolite")),
            dict(profileID=api, value=dict(planType="plus"))]), encoding="utf-8")
        self.assertEqual([a.get("plan") for a in self.call("list")["accounts"]], ["Pro100", None, None])
        self.store.update_quota(one, dict(window, planType="unknown"))
        self.store.update_quota(two, dict(window, planType="untrusted plan"))
        self.assertEqual([a.get("plan") for a in self.call("list")["accounts"]], ["Pro100", None, None])
        for raw, label in (("pro", "Pro"), ("prolite", "Pro100"), ("pro_lite", "Pro100"),
                           ("Pro100", "Pro100"), ("pro_100", "Pro100"), ("promax", "Pro Max"),
                           ("Plus", "Plus")):
            with self.subTest(raw=raw):
                self.store.update_quota(one, dict(window, planType=raw))
                self.assertEqual(self.call("list")["accounts"][0]["plan"], label)
        self.assertNotIn(b"untrusted plan", self.store.usage.read_bytes())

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
        with self.assertRaisesRegex(AccountError, "login_failed"):
            self.store.import_login(member("second"), target=one)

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

    @unittest.skipUnless(profiles._tomllib, "Needs a compatible TOML reader")
    def test_codex_inserts_top_level_settings_inside_active_overlay(self):
        original = (b'model_provider = "previous"\r\nmodel = "before" # keep\r\n'
                    b'cli_auth_credentials_store = "keyring"\r\n[tui]\r\nnotifications = true\r\n')
        self.config.write_bytes(original)
        target = self.store.import_login(login("acct-new"))["accounts"][0]["id"]
        self.activate(self.api(model="fixture"))
        header, rest = self.config.read_bytes().split(b"\n", 1)
        proxy = b'respect_system_proxy = true\r\n'
        notify = b'# Codex notification hook\r\nnotify = [\r\n  "tool", "--alert",\r\n]\r\n'
        extra = b'# unrelated\n[projects.demo]\ntrust_level = "trusted"\n'
        edited = proxy + header + b"\n" + notify + rest.replace(b"notifications = true", b"notifications = false") + extra
        self.config.write_bytes(edited)
        # Re-open the existing prefix/displaced/tableHash activation record.
        self.store = DesktopAccounts(self.data, self.home)
        self.activate(target)
        self.assertNotIn(b"fixture-key", self.config.read_bytes())
        self.assertIn(proxy + notify, self.config.read_bytes())
        self.assertEqual(self.auth.read_bytes(), login("acct-new"))
        # An insertion between managed subscription settings is also legitimate.
        extra_top = b'# Codex\nsandbox_mode = "read-only"\n'
        modified = self.config.read_bytes().replace(b'cli_auth_credentials_store = "file"',
                                                    extra_top + b'cli_auth_credentials_store = "file"')
        self.config.write_bytes(modified)
        self.activate("restore")
        expected = extra_top + proxy + notify + original.replace(b"notifications = true", b"notifications = false") + extra
        self.assertEqual(self.config.read_bytes(), expected)
        self.assertFalse(self.auth.exists())

    @unittest.skipUnless(profiles._tomllib, "Needs a compatible TOML reader")
    def test_notify_between_marker_and_provider_without_previous_config(self):
        self.activate(self.api())
        header, rest = self.config.read_bytes().split(b"\n", 1)
        hook = b'notify = ["local-hook"]\n'
        self.config.write_bytes(header + b"\n" + hook + rest)
        self.activate("restore")
        self.assertEqual(self.config.read_bytes(), hook)

    @unittest.skipUnless(profiles._tomllib, "Needs a compatible TOML reader")
    def test_windows_rewrite_of_active_api_to_crlf(self):
        original = b'model = "before" # keep\r\n[editor]\r\nenabled = true\r\n'
        self.config.write_bytes(original)
        self.activate(self.api(model="fixture"))
        hook = b'notify = ["local-hook"]\r\n'
        extra = b'[projects.demo]\r\ntrust_level = "trusted"\r\n'
        active = self.config.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        edited = active.replace(b"model_provider =", hook + b"model_provider =", 1) + extra
        for before, after in ((b"fixture-key", b"changed-key"),
                              (b"example.test", b"changed.test"),
                              (b"base_url =", b"base_url  =")):
            with self.subTest(field=before):
                changed = edited.replace(before, after)
                self.config.write_bytes(changed)
                with self.assertRaisesRegex(AccountError, "conflict"):
                    self.call("review", id="restore")
                self.assertEqual(self.config.read_bytes(), changed)
        self.config.write_bytes(edited)
        self.activate("restore")
        self.assertEqual(self.config.read_bytes(), hook + original + extra)

    @unittest.skipUnless(profiles._tomllib, "Needs a compatible TOML reader")
    def test_interleaved_overlay_conflicts_never_write(self):
        self.config.write_bytes(b'model = "before"\n')
        self.activate(self.api(model="fixture"))
        registered = {p: p.read_bytes() for p in (self.store.activation, self.store.registry)}
        head, body = self.config.read_bytes().split(b"\n", 1)
        notice = b'notify = ["local-hook"]\n'
        prefix = head + b"\n" + notice
        model = b'model = "fixture"\n'
        provider = body.split(b"\n", 1)[0] + b"\n"
        table = body[body.index(b"\n[model_providers."):]
        marker = b"# Aster suspended [model]"
        cases = {
            "commented header": b"# " + prefix + body,
            "quoted header": b"note = '''\n" + head + b"\n'''\n" + notice + body,
            "duplicate header": head + b"\n" + prefix + body,
            "header inside array": b"note = [\n" + head + b"\n]\n" + notice + body,
            "duplicate model": prefix + model + body,
            "commented model": prefix + body.replace(model, b"# " + model),
            "quoted model": prefix + body.replace(model, b"note = '''\n" + model + b"'''\n"),
            "quoted provider with real assignment": prefix + b"note = '''\n" + provider + b"'''\n" + body,
            "model in table": prefix + b"[other]\n" + body,
            "changed provider": prefix + body.replace(provider, b'model_provider = "manual"\n'),
            "changed model": prefix + body.replace(model, b'model = "manual"\n'),
            "changed credential": prefix + body.replace(b"fixture-key", b"changed-key"),
            "extra provider key": prefix + body + b'request_max_retries = 3\n',
            "duplicate provider table": prefix + body + table,
            "quoted provider table": prefix + b"note = '''" + table + b"'''\n" + body,
            "commented suspended key": prefix + body.replace(marker, b"# " + marker),
            "quoted suspended key": prefix + body.replace(marker, b"note = '''\n" + marker + b"\n'''"),
        }
        for name, edited in cases.items():
            with self.subTest(name=name):
                self.config.write_bytes(edited)
                with self.assertRaisesRegex(AccountError, "conflict"):
                    self.call("review", id="restore")
                self.assertEqual(self.config.read_bytes(), edited)
                self.assertFalse(self.auth.exists())
                for path, value in registered.items():
                    self.assertEqual(path.read_bytes(), value)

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

    def test_first_subscription_switch_preserves_manual_and_mixed_credentials(self):
        target = self.store.import_login(login("acct-target"))["accounts"][0]["id"]
        mixed = dict(json.loads(login("acct-sample")), OPENAI_API_KEY="manual")
        for raw in (b'{"OPENAI_API_KEY":"manual"}', json.dumps(mixed).encode(), b'{"other":null}'):
            with self.subTest(raw=raw):
                self.auth.write_bytes(raw)
                with self.assertRaisesRegex(AccountError, "conflict"):
                    self.call("review", id=target)
                self.assertEqual(self.auth.read_bytes(), raw)
                self.assertFalse(self.store.activation.exists())

    def test_only_known_empty_placeholders_are_signed_out(self):
        for raw in (None, b'{}', b'{"OPENAI_API_KEY":"  ","tokens":null}',
                    b'{"auth_mode":"chatgpt","last_refresh":null,"tokens":{}}',
                    b'{"tokens":{"account_id":null,"id_token":"","access_token":" ","refresh_token":null}}'):
            with self.subTest(raw=raw):
                self.assertTrue(profiles._signed_out(raw))
        for raw in (b'', b'{', b'null', b'[]', b'{"other":null}', b'{"auth_mode":{}}',
                    b'{"last_refresh":42}', b'{"OPENAI_API_KEY":false}', b'{"OPENAI_API_KEY":"manual"}',
                    b'{"tokens":""}', b'{"tokens":{"unknown":null}}', b'{"tokens":{"id_token":1}}',
                    b'{"tokens":{"refresh_token":"present"}}', b'{"tokens":{"account_id":"present"}}',
                    b'{"tokens":{"id_token":"present"}}', b'{"tokens":{"access_token":"present"}}'):
            with self.subTest(raw=raw):
                self.assertFalse(profiles._signed_out(raw))
        self.assertFalse(profiles._signed_out(b'{}' + b' ' * (1024 * 1024)))

    def test_signed_out_subscription_can_be_reselected_or_removed_after_review(self):
        self.auth.write_bytes(login("acct-first"))
        one = self.call("capture")["accounts"][0]["id"]
        for placeholder in (None, b'{"tokens":{}}'):
            if placeholder is None:
                self.auth.unlink()
            else:
                self.auth.write_bytes(placeholder)
            row, = self.call("list")["accounts"]
            self.assertFalse(row["active"])
            self.assertTrue(row["canRemove"])
            with self.assertRaisesRegex(AccountError, "confirmation"):
                self.call("remove", id=one)
            self.assertTrue(self.activate(one)["accounts"][0]["active"])
            self.assertEqual(self.auth.read_bytes(), login("acct-first"))
        self.auth.unlink()
        self.assertFalse(self.remove(one)["accounts"])
        self.assertFalse(self.auth.exists())
        self.assertFalse((self.store.files / one / "auth.json").exists())

    def test_reviewed_subscription_can_sign_out_before_confirmation(self):
        self.auth.write_bytes(login("acct-first"))
        self.call("capture")
        two = self.store.import_login(login("acct-second"))["accounts"][1]["id"]
        api = self.api()
        # Before the first activation, then with an existing activation record.
        token = self.call("review", id=two)["review"]["confirmation"]
        self.auth.unlink()
        result = self.call("switch", id=two, confirmation=token)
        self.assertTrue(result["accounts"][1]["active"])
        self.assertEqual(self.auth.read_bytes(), login("acct-second"))
        with self.assertRaisesRegex(AccountError, "confirmation"):
            self.call("switch", id=two, confirmation=token)
        token = self.call("review", id=api)["review"]["confirmation"]
        self.auth.write_bytes(b'{"tokens":{"access_token":null}}')
        result = self.call("switch", id=api, confirmation=token)
        self.assertTrue(result["accounts"][2]["active"])
        self.assertEqual(self.auth.read_bytes(), b'{"tokens":{"access_token":null}}')

    def test_sign_out_does_not_approve_other_file_changes(self):
        self.auth.write_bytes(login("acct-first"))
        one = self.call("capture")["accounts"][0]["id"]
        two = self.store.import_login(login("acct-second"))["accounts"][1]["id"]
        for path, change in ((self.config, b""), (self.store.files / one / "auth.json", login("acct-first", "new")),
                             (self.store.files / two / "auth.json", login("acct-second", "new"))):
            with self.subTest(path=path.name):
                self.auth.write_bytes(login("acct-first"))
                token = self.call("review", id=two)["review"]["confirmation"]
                self.auth.unlink()
                path.write_bytes(change)
                with self.assertRaisesRegex(AccountError, "conflict"):
                    self.call("switch", id=two, confirmation=token)
                self.assertFalse(self.auth.exists())
                self.assertEqual(path.read_bytes(), change)
                self.assertFalse(self.store.activation.exists())

    def test_review_does_not_allow_unknown_logout_or_changed_login(self):
        self.auth.write_bytes(login("acct-first"))
        self.call("capture")
        two = self.store.import_login(login("acct-second"))["accounts"][1]["id"]
        for raw in (b'{"unrecognized":null}', b'{"tokens":{"other":""}}', b'{"OPENAI_API_KEY":"manual"}',
                    login("acct-new"), login("acct-first", "rotated")):
            with self.subTest(raw=raw):
                self.auth.write_bytes(login("acct-first"))
                token = self.call("review", id=two)["review"]["confirmation"]
                self.auth.write_bytes(raw)
                with self.assertRaisesRegex(AccountError, "conflict"):
                    self.call("switch", id=two, confirmation=token)
                self.assertEqual(self.auth.read_bytes(), raw)
                self.assertFalse(self.store.activation.exists())
        self.auth.write_bytes(login("acct-first"))
        self.activate(self.api())
        token = self.call("review", id=two)["review"]["confirmation"]
        self.auth.unlink()
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.call("switch", id=two, confirmation=token)

    def test_expired_signed_out_account_allows_switching_and_protects_manual_keys(self):
        self.auth.write_bytes(login("acct-expired"))
        one = self.call("capture", name="Expired")["accounts"][0]["id"]
        two = self.store.import_login(login("acct-backup"), "Backup")["accounts"][1]["id"]
        api_id = self.api(name="Fallback")
        # 1. Signed out after capture (no desktop-activation.json yet): auth.json deleted by Codex.
        self.auth.unlink()
        listed = {row["id"]: row for row in self.call("list")["accounts"]}
        self.assertFalse(listed[one]["active"])
        self.activate(two)
        self.assertEqual(self.auth.read_bytes(), login("acct-backup"))
        # 2. Signed out after switch (desktop-activation.json present): placeholder auth.json with null tokens.
        self.auth.write_bytes(b'{"OPENAI_API_KEY": null, "tokens": null}')
        listed = {row["id"]: row for row in self.call("list")["accounts"]}
        self.assertFalse(listed[two]["active"])
        self.activate(one)
        self.assertEqual(self.auth.read_bytes(), login("acct-expired"))
        # 3. Signed out again, then switch to an API profile cleanly.
        self.auth.unlink()
        self.activate(api_id)
        self.assertTrue(self.call("list")["canRestore"])
        # 4. Untracked manual OPENAI_API_KEY in auth.json must still raise conflict.
        self.activate(one)
        self.auth.write_bytes(b'{"OPENAI_API_KEY": "sk-untracked", "tokens": null}')
        with self.assertRaisesRegex(AccountError, "conflict"):
            self.activate(two)


if __name__ == "__main__":
    unittest.main()

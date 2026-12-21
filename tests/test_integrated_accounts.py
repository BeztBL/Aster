"""The usage reader must use one registry and must never open per-account secrets."""
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import engine


class IntegratedAccountTests(unittest.TestCase):
    def test_integrated_registry_replaces_old_metadata(self):
        with tempfile.TemporaryDirectory() as home, patch.multiple(engine, HOME=home, BASE_DIR=home), \
                patch.dict(engine.os.environ, {"XDG_CONFIG_HOME":home}, clear=True):
            old = Path(home, "Library/Application Support/Codex Account Switcher")
            new = Path(home, "Accounts")
            for folder, name in ((old, "Legacy"), (new, "Current")):
                folder.mkdir(parents=True)
                account = {"id": "profile-" + name, "displayName": name, "apiProvider": "miaoapi"}
                (folder / "accounts.json").write_text(json.dumps({"accounts": [account], "activeAccountID": account["id"]}))
                result = list(engine.load_codex_switcher_metadata().values())
                self.assertEqual([row["label"] for row in result], [name])
                self.assertTrue(result[0]["isActive"])
            (new / "accounts.json").write_text('{"accounts":[]}')
            self.assertEqual(engine.load_codex_switcher_metadata(), {})


class CustomAccountTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.now = datetime(2026, 8, 2, 12, tzinfo=timezone.utc)
        self.registry = self.root / "Accounts" / "accounts.json"
        self.registry.parent.mkdir()
        self.pid = "11111111-2222-3333-4444-555555555555"
        self.provider = "aster-" + self.pid.replace("-", "")
        self.key = engine.api_profile_key(engine.provider_id(self.provider), self.pid)
        self.profile = {
            "id": self.pid, "apiProvider": self.provider, "note": "实验室 · West",
            "displayName": "Custom API", "lastUsedAt": self.now.isoformat(),
            "apiBaseURL": "https://private.example/v1", "apiModel": "hidden-model",
        }
        mocks = patch.multiple(engine, HOME=temp.name, BASE_DIR=temp.name, TASKS_DIR="",
                               discover_sources=lambda: [], REPORT_HTML_PATH=str(self.root / "report.html"))
        mocks.start()
        self.addCleanup(mocks.stop)

    def save(self, *profiles):
        self.registry.write_text(json.dumps({"accounts": profiles, "activeAccountID": self.pid}))

    def test_only_alias_is_published_and_unsafe_notes_use_generic_label(self):
        for note in (None, [], "", "sk-demo", "eyJtest", "name@example.com", "https://private.example",
                     "private.example", "127.0.0.1", "abcdef1234567890", "token demo", "acct-test"):
            with self.subTest(note=note):
                self.save(dict(self.profile, note=note, displayName="private.example"))
                meta = engine.load_codex_switcher_metadata()[self.key]
                self.assertEqual(meta["label"], "Custom API")
                self.assertTrue(meta["isActive"])

    def test_provider_matches_profile_across_switches_and_untimed_entries(self):
        provider_b = "aster-" + "a" * 32
        second = dict(self.profile, id="other", apiProvider=provider_b, note="Studio")
        key_b = engine.api_profile_key(engine.provider_id(provider_b), "other")
        self.save(second, self.profile, {"id": "old", "apiProvider": "miaoapi-global"})
        resolver = engine.Attribution(engine.load_codex_switcher_metadata(), self.now.timestamp(), str(self.root))
        for provider, key in [(self.provider, self.key), (provider_b, key_b)]:
            self.assertEqual(resolver.resolve({}, {"codexProvider": provider}), (key, "provider"))
            self.assertEqual(resolver.resolve({"codexProvider": engine.provider_id(provider)},
                                              {"k": "sqlite", "timeEstimated": True}), (key, "provider"))
        self.assertEqual(resolver.resolve({}, {"codexProvider": "miaoapi"}), ("api:miaoapi", "unresolved"))
        self.assertEqual(resolver.resolve({}, {"codexProvider": self.provider, "codexEventAccountId": "acct-demo"}),
                         ("acct:acct-demo", "event"))
        self.save(self.profile, dict(second, apiProvider=self.provider))
        resolver = engine.Attribution(engine.load_codex_switcher_metadata(), self.now.timestamp(), str(self.root))
        self.assertEqual(resolver.resolve({}, {"codexProvider": self.provider})[1], "unresolved")

    def test_rollout_dashboard_history_and_export_keep_configuration_private(self):
        self.save(self.profile)
        secret = self.registry.parent / "accounts" / self.pid / "api-key"
        secret.parent.mkdir(parents=True)
        secret.write_text("sk-local-sentinel")
        rollout = self.root / "rollout.jsonl"
        rows = [{"type": "session_meta", "payload": {"model_provider": self.provider}},
                {"type": "event_msg", "timestamp": "2026-08-02T10:00:00Z", "payload": {
                    "type": "token_count", "info": {"total_token_usage": {"total_tokens": 42},
                                                     "last_token_usage": {"input_tokens": 42}}}}]
        rollout.write_text("".join(json.dumps(row) + "\n" for row in rows))
        steps, _ = engine.parse_codex_rollout(str(rollout), "demo", self.now.timestamp())
        entries = {"codex:test": {"app": "codex", "steps": steps}}
        for private in (False, True):
            snapshot = {"catalog": {}, "day": "2026-08-02", "localConfig": {"privacyMode": private}}
            with patch.dict(engine.os.environ, AI_USAGE_HUB_PRIVACY="0"), patch("builtins.open", wraps=open) as reads:
                data = engine.build_payload(engine.PriceResolver({}, {}), snapshot, self.now, entries,
                                            set(entries), include_conversations=True, include_explorer=True)
                report = Path(engine.write_html_report(data)).read_text(encoding="utf-8")
            self.assertNotIn(str(secret), [str(call.args[0]) for call in reads.call_args_list if call.args])
            account, = data["codexAccounts"]
            self.assertEqual(account["label"], "API 1" if private else self.profile["note"])
            self.assertEqual(account["key"], self.key)
            self.assertEqual(data["codexAccountScopes"][self.key]["ranges"]["all"]["totalTokens"], 42)
            exported = json.dumps([data, steps], ensure_ascii=False) + report
            history = (self.root / "codex_attribution.json").read_text()
            self.assertNotIn(self.profile["note"], history)
            if private:
                self.assertNotIn(self.profile["note"], exported)
            for value in ("private.example", "hidden-model", "sk-local-sentinel", self.pid, self.provider,
                          "_dedicatedProvider"):
                self.assertNotIn(value, exported + history)

"""Activity must describe recent events, even when a ledger includes estimates."""
import csv
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine
import gemini_usage


class ActivityTests(unittest.TestCase):
    now = datetime(2026, 1, 15, 0, 2, 0, 500000, tzinfo=timezone(timedelta(hours=8)))
    ep = now.timestamp()

    def step(self, ago, **extra):
        return {"k": "0", "t": self.ep - ago, "m": "openai/gpt-6.1-sol",
                "in": 10, "cr": 20, "cw": 5, "out": 1, **extra}

    def payload(self, entries, privacy=False, accounts=None):
        config = {"catalog": {}, "day": self.now.date().isoformat(),
                  "localConfig": {"privacyMode": privacy}}
        sources = [{"app": "codex", "accountId": "acct-x"}]
        with patch.dict(os.environ, AI_USAGE_HUB_PRIVACY="0"), patch.multiple(
            engine, discover_sources=lambda: sources, TASKS_DIR="",
            load_codex_switcher_metadata=lambda: accounts or {},
        ):
            return engine.build_payload(engine.PriceResolver({}, {}), config, self.now,
                                        entries, set(entries), include_conversations=True)

    def report(self, payload):
        with tempfile.TemporaryDirectory() as td, patch.object(
                engine, "REPORT_HTML_PATH", os.path.join(td, "report.html")):
            return Path(engine.write_html_report(payload)).read_text(encoding="utf-8")

    def test_rolling_boundaries_across_midnight_and_scopes(self):
        steps = [self.step(ago, codexAccountId="acct-x") for ago in (86400.001, 86400, 300, 299.999, 0)]
        steps.append(self.step(60, codexAccountId="acct-y"))
        data = self.payload({"codex:one": {"steps": steps}, "claude:two": {"steps": [self.step(42)]}})
        self.assertEqual(data["scopes"]["all"]["activity"], {"tokens5m": 144, "steps5m": 4, "lastAt": self.ep})
        codex = data["scopes"]["codex"]
        self.assertEqual(codex["activity"]["tokens5m"], 108)
        self.assertEqual(codex["ranges"]["today"]["totalTokens"], 72)
        self.assertEqual(codex["ranges"]["24h"]["totalTokens"], 180)
        self.assertEqual(codex["charts"]["h24_15m"][-1]["cumTokens"], 180)
        self.assertEqual(codex["charts"]["h24_15m"][0]["totalTokens"], 36)
        account = data["codexAccountScopes"][engine.public_account_key("acct:acct-x")]
        self.assertEqual(account["activity"]["tokens5m"], 72)
        self.assertEqual(account["ranges"]["all"]["conversationCount"], 1)
        for scope in [*data["scopes"].values(), *data["codexAccountScopes"].values()]:
            self.assertEqual(scope["charts"]["today_5m"][-1]["totalTokens"], scope["activity"]["tokens5m"])

    def test_invalid_and_future_events_leave_no_account_or_conversation(self):
        bad = [self.step(0, t=t, codexAccountId="acct-future")
               for t in (self.ep + .001, -1, "bad", "nan", None, float("inf"))]
        data = self.payload({"codex:future": {"steps": bad}, "codex:valid": {"steps": [self.step(360)]}})
        self.assertEqual(data["countsByApp"]["codex"], 1)
        self.assertEqual([c["id"] for c in data["conversations"]], ["codex:valid"])
        self.assertEqual([a["key"] for a in data["codexAccounts"]], ["unknown"])
        self.assertEqual(data["ranges"]["all"]["totalTokens"], 36)
        self.assertEqual(data["scopes"]["all"]["activity"],
                         {"tokens5m": 0, "steps5m": 0, "lastAt": self.ep - 360})

    def test_untimed_and_estimated_usage_does_not_trigger_activity(self):
        data = self.payload({
            "codex:summary": {"steps": [self.step(1, k="sqlite")]},
            "codex:mtime": {"steps": [self.step(2, timeEstimated=True)]},
            "codex-profile:day": {
                "app": "codex", "codexProfile": {"day": "2026-01-14", "local": 0, "official": 36},
                "steps": [self.step(200, profileRates=dict.fromkeys(engine.CODEX_PROFILE_METERS, 1))],
            },
        })
        scope = data["scopes"]["codex"]
        self.assertEqual(scope["activity"], {"tokens5m": 0, "steps5m": 0, "lastAt": None})
        for key in ("today_5m", "today_15m", "h24_1h", "d7_6h"):
            self.assertEqual(scope["charts"][key][-1]["cumTokens"], 0)
        self.assertEqual(scope["dailySeries"][-1]["cumTokens"], 108)
        self.assertEqual(scope["ranges"]["24h"]["totalTokens"], 72)
        self.assertEqual(scope["ranges"]["all"]["estimatedTokens"], 36)
        self.assertEqual(scope["ranges"]["all"]["profileTokens"], 36)
        self.assertEqual(scope["ranges"]["all"]["conversationCount"], 2)
        self.assertIn("数据库汇总", self.report(data))

    def test_other_sources_do_not_convert_missing_timestamps_to_recent_events(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "session.jsonl"
            path.write_text(json.dumps({"input_tokens": 2}) + "\n", encoding="utf-8")
            agy = engine.parse_agy_file(path, "a", path.stat().st_size, self.ep)
            row = {"type": "assistant", "message": {"id": "abc", "model": "test",
                                                     "usage": {"input_tokens": 3}}}
            path.write_text(json.dumps(row) + "\n", encoding="utf-8")
            claude = engine.parse_claude_file(path, "b", path.stat().st_size, self.ep)
            gemini = gemini_usage._step({"id": "c", "type": "gemini", "tokens": {"input": 4}}, self.ep)
            entries = {"agy:a": agy, "claude:b": claude, "gemini:c": {"steps": [gemini]},
                       "claude:old": {"size": 1, "steps": [self.step(10)]}}
            scope = self.payload(entries)["scopes"]["all"]
            self.assertEqual(scope["activity"]["tokens5m"], 0)
            self.assertEqual(scope["ranges"]["all"]["totalTokens"], 45)
            # One valid time on a repeated message is better than file modification time.
            timed = dict(row, timestamp=self.now.isoformat())
            for records in ((row, timed), (timed, row)):
                path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
                entries["claude:b"] = engine.parse_claude_file(path, "b", path.stat().st_size, self.ep - 500)
                self.assertEqual(self.payload(entries)["scopes"]["all"]["activity"]["tokens5m"], 3)

    def test_deepseek_historical_total_and_new_delta(self):
        entries = {}
        with tempfile.TemporaryDirectory() as td, patch.object(engine, "DSH_PROJCACHE_DIR", td):
            path = Path(td) / "test.json"
            for count in (90, 111):
                rows = {"tokenUsage": {"val": {"totals": {"outputTokens": count}}},
                        "sessionStats": {"val": {"steps": 3}},
                        "timeContext": {"val": {"lastMessageTime": int(self.ep * 1000)}}}
                path.write_text(json.dumps({"record": {"rows": rows}}), encoding="utf-8")
                self.assertTrue(engine.sync_dsh_entries(entries, set()))
                scope = self.payload(entries)["scopes"]["dsh"]
                self.assertEqual(scope["activity"]["tokens5m"], count - 90)
                self.assertEqual(scope["ranges"]["today"]["totalTokens"], count)

    def test_private_account_labels_titles_and_cache_columns(self):
        entries = {"codex:one": {"title": "Private title", "steps": [self.step(0, codexAccountId="acct-x")]}}
        normal = self.payload(entries)
        self.assertNotIn("acct-x", json.dumps(normal))
        self.assertEqual(normal["conversations"][0]["title"], "Private title")
        custom = {"acct:acct-x": {"label": "Custom label", "kind": "account", "isActive": True}}
        private = self.payload(entries, privacy=True, accounts=custom)
        serialized = json.dumps(private)
        self.assertNotIn("acct-x", serialized)
        self.assertNotIn("Custom label", serialized)
        self.assertNotIn("Private title", serialized)
        self.assertNotIn("accountSuffix", private["detectedSources"][0])
        self.assertEqual(private["codexAccounts"][0]["labelEn"], "Account 1")
        row = private["conversations"][0]
        self.assertIn(row["codexAccountKey"], private["codexAccountScopes"])
        self.assertEqual((row["cacheReadTokens"], row["cacheWriteTokens"]), (20, 5))
        report = self.report(private)
        self.assertNotIn("Private title", report)
        self.assertIn("缓存读取", report)
        self.assertIn("缓存写入", report)


class IsolatedImportTests(unittest.TestCase):
    def test_bundled_xai_import_in_isolated_mode_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "usage.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["Billing Item ID", "Event Time", "Product", "Charge Category", "Usage", "Model"])
                writer.writerow(["demo", "2026-01-01T12:00:00Z", "grok", "usage",
                                 '{"prompt-text-tokens":100}', "grok-4.7"])
            env = dict(os.environ, AI_USAGE_HUB_DATA_DIR=td, AI_USAGE_HUB_OFFLINE="1")
            for expected in ((1, 0), (0, 1)):
                output = subprocess.check_output(
                    [sys.executable, "-I", "-B", str(ROOT / "engine.py"), "--import-xai-csv", str(path)],
                    cwd=td, env=env,
                )
                result = json.loads(output)
                self.assertEqual((result["imported"], result["duplicate"]), expected)


if __name__ == "__main__":
    unittest.main()

"""Regression coverage for resumed Codex conversations and shared providers."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine
from codex_attribution import Attribution, api_profile_key, public_account_key, reset_fields

NOW = datetime(2026, 2, 20, 12, tzinfo=timezone.utc)
T = NOW.timestamp()


def iso(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat()


def step(at, count=10, **fields):
    return {"k": "0", "t": at, "in": count, "m": "demo", **fields}


def profile(pid, used, provider="miaoapi", **fields):
    return {"id": pid, "apiProvider": provider, "displayName": "Alias " + pid,
            "lastUsedAt": iso(used), "createdAt": iso(used - 10000), **fields}


class AttributionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = str(self.root / ".codex" / "sessions" / "rollout-demo.jsonl")
        self.entry = {"app": "codex", "sourcePath": self.source, "codexAccountId": "acct-old",
                      "codexProvider": "miaoapi"}
        self.a, self.b = [api_profile_key("miaoapi", "private-" + x) for x in "ab"]
        self.history = self.root / "codex_attribution.json"
        self.report = self.root / "report.html"
        mocks = patch.multiple(engine, BASE_DIR=str(self.root), HOME=str(self.root),
                               _codex_switcher_dirs=lambda: [str(self.root)], discover_sources=lambda: [],
                               TASKS_DIR="", REPORT_HTML_PATH=str(self.report))
        mocks.start()
        self.addCleanup(mocks.stop)

    def switcher(self, accounts, active="private-b", cache=()):
        (self.root / "accounts.json").write_text(json.dumps({"accounts": accounts, "activeAccountID": active}))
        (self.root / "usage-cache.json").write_text(json.dumps({"entries": list(cache)}))
        return engine.load_codex_switcher_metadata()

    def resolve(self, at, **extra):
        return self.resolver.resolve(self.entry, step(at, **extra))

    def refresh(self, meta, now=T):
        self.resolver = Attribution(meta, now, str(self.root), str(self.root))

    def payload(self, steps, private=False):
        config = {"catalog": {}, "day": NOW.date().isoformat(), "localConfig": {"privacyMode": private}}
        with patch.dict(os.environ, AI_USAGE_HUB_PRIVACY="0"):
            return engine.build_payload(engine.PriceResolver({}, {}), config, NOW,
                                        {"codex:one": dict(self.entry, steps=steps)}, {"codex:one"},
                                        include_conversations=True)

    def test_same_provider_profiles_switch_back_reorder_and_persist(self):
        a = profile("private-a", T - 12000)
        b = profile("private-b", T - 200, "miaoapi-global-2")
        self.refresh(self.switcher([a], "private-a"), T - 201)
        self.refresh(self.switcher([b, a]), T - 100)
        self.assertEqual(self.resolve(T - 201), (self.a, "switch"))
        self.assertEqual(self.resolve(T - 200), (self.b, "switch"))
        a["lastUsedAt"] = iso(T - 70)
        self.refresh(self.switcher([a, b], "private-a"))
        self.assertEqual([self.resolve(t)[0] for t in (T - 10000, T - 150, T)], [self.a, self.b, self.a])
        saved = self.history.read_text()
        self.assertNotIn("private-", saved)
        self.assertNotIn("Alias", saved)
        if os.name == "posix":
            self.assertEqual(self.history.stat().st_mode & 0o777, 0o600)
        self.refresh(self.switcher([a], "private-a"))
        self.assertEqual(self.resolve(T - 150), ("api:miaoapi", "unresolved"))

    def test_sparse_switches_estimates_and_other_homes_do_not_backfill(self):
        a = profile("private-a", T - 20000)
        b = profile("private-b", T - 100)
        self.refresh(self.switcher([a, b]))
        for t in (T - 30000, T - 12000):
            self.assertEqual(self.resolve(t), ("api:miaoapi", "unresolved"))
        for x in ({"k": "sqlite"}, {"timeEstimated": True}, {"codexLocal": False}):
            self.assertEqual(self.resolve(T, **x), ("api:miaoapi", "unresolved"))
        self.assertEqual(self.resolve(T, codexProvider="openrouter"), ("api:openrouter", "provider"))
        self.assertEqual(self.resolver.resolve(dict(self.entry, sourcePath=self.source.replace(".codex", ".codex-alt")),
                                               step(T))[1], "unresolved")

    def test_tied_future_and_invalid_switches_and_corrupt_file(self):
        self.history.write_text("bad-json")
        for other in (profile("private-a", T - 100), profile("private-a", T + 1),
                      profile("private-a", T - 80, createdAt=iso(T - 30))):
            self.refresh(self.switcher([profile("private-b", T - 100), other]))
            self.assertEqual(self.resolve(T)[1], "unresolved" if other["lastUsedAt"] == iso(T - 100) else "switch")
        self.assertEqual(self.history.read_text(), "bad-json")

    def test_quota_matching_split_resets_collisions_and_expiry(self):
        self.entry["codexProvider"] = "openai"
        a = profile("sub-a", T - 400, "", accountID="acct-old")
        b = profile("sub-b", T - 200, "", accountID="acct-new")
        cache = [{"profileID": "sub-a", "usage": {"resetsAt": iso(T + 100), "fiveHourResetsAt": iso(T + 200)}},
                 {"profileID": "sub-b", "usage": {"resetsAt": iso(T + 900), "fiveHourResetsAt": iso(T + 800)}}]
        self.refresh(self.switcher([a, b], "sub-b", cache))
        self.assertEqual(self.resolve(T - 230, codexWeekReset=T + 902), ("acct:acct-new", "quota"))
        self.assertEqual(self.resolve(T - 100, codexFiveHourReset=T + 198), ("acct:acct-old", "quota"))
        self.assertEqual(self.resolve(T - 100, codexWeekReset=T + 100, codexFiveHourReset=T + 800),
                         ("unknown", "unresolved"))
        self.assertEqual(self.resolve(T - 100, codexWeekReset=T + 100, codexEventAccountId="acct-explicit"),
                         ("acct:acct-explicit", "event"))
        self.assertEqual(self.resolve(T - 100), ("acct:acct-new", "switch"))
        self.assertEqual(self.resolve(T - 19000, codexFiveHourReset=T + 800), ("unknown", "unresolved"))
        self.assertEqual(self.resolve(T - 100, timeEstimated=True, codexWeekReset=T + 100)[1], "unresolved")
        self.assertEqual(self.resolve(T - 1000, codexWeekReset=T + 903)[1], "unresolved")
        self.refresh(self.switcher([a, b], "sub-b"))
        self.assertEqual(self.resolve(T - 230, codexWeekReset=T + 900), ("acct:acct-new", "quota"))
        cache[0]["usage"]["resetsAt"] = iso(T + 900)
        self.refresh(self.switcher([b, a], "sub-b", cache))
        self.assertEqual(self.resolve(T - 230, codexWeekReset=T + 900), ("unknown", "unresolved"))
        self.assertNotIn("acct-old", self.history.read_text())

    def test_breakdown_scopes_filter_privacy_and_html(self):
        a = profile("private-a", T - 280, "miaoapi-cn-2", displayName="<Demo>")
        b = profile("private-b", T - 100, "miaoapi-global")
        self.switcher([a, b])
        steps = [step(T - 300, 1), step(T - 279, 4), step(T - 101, 5), step(T - 99, 6)]
        data = self.payload(steps)
        row, = data["conversations"]
        self.assertEqual(data["countsByApp"]["codex"], 1)
        self.assertNotIn("codexAccountKey", row)
        self.assertEqual({r["key"]: (r["totalTokens"], r["steps"]) for r in row["codexBreakdown"]},
                         {"api:miaoapi": (1, 1), self.a: (9, 2), self.b: (6, 1)})
        accounts = {r["key"]: r for r in data["codexAccounts"]}
        self.assertTrue(accounts[self.b]["isActive"])
        self.assertEqual(accounts[self.b]["lastAttribution"], "switch")
        self.assertTrue(accounts["api:miaoapi"]["unresolved"])
        self.assertNotIn("_used", json.dumps(accounts))
        for period, summary in data["scopes"]["codex"]["ranges"].items():
            self.assertEqual((summary["totalTokens"], summary["inferredTokens"], summary["conversationCount"]),
                             (16, 15, 1))
            self.assertEqual(sum(s["ranges"][period]["totalTokens"]
                                 for s in data["codexAccountScopes"].values()), 16)
        engine.write_html_report(data)
        self.assertIn("&lt;Demo&gt; · 9 tokens", self.report.read_text(encoding="utf-8"))
        with patch.dict(os.environ, AI_USAGE_HUB_PRIVACY="1"):
            engine.write_html_report(data)
            self.assertNotIn("Demo", self.report.read_text(encoding="utf-8"))
        private = self.payload(steps, private=True)
        self.assertNotIn("Demo", json.dumps(private))
        self.assertNotIn("private-", json.dumps(private))
        self.assertEqual({m["label"] for m in private["codexAccounts"] if not m.get("unresolved")}, {"API 1", "API 2"})

    def test_explicit_turn_and_event_ids_survive_incremental_parse(self):
        path = Path(self.source)
        path.parent.mkdir(parents=True)
        def token(n, **extra):
            return {"type": "event_msg", "timestamp": iso(T - 100 + n), "payload": {
                "type": "token_count", "info": {"total_token_usage": {"total_tokens": n},
                                               "last_token_usage": {"input_tokens": 1}}, **extra}}
        def append(*rows):
            with path.open("a", encoding="utf-8") as stream:
                for row in rows:
                    stream.write(json.dumps(row) + "\n")
        append({"type": "session_meta", "payload": {"creator_account_id": "acct-old", "model_provider": "openai"}},
               token(1), {"type": "turn_context", "payload": {"account_id": "acct-new"}})
        n = path.stat().st_size
        steps, creator, cursor = engine.read_codex_rollout(path, "demo", T, n, {})
        prior = {"size": n, "sourcePath": str(path), "codexCursor": cursor,
                 "steps": steps, "codexRolloutAccountId": creator}
        append(token(2, rate_limits={"primary": {"window_minutes": 10080, "resets_at": T + 100},
                                     "secondary": {"window_minutes": 300, "resets_at": T + 50}}),
               token(3, account_id="acct-third"), {"type": "turn_context", "payload": {}},
               token(4), {"type": "session_meta", "payload": {"creator_account_id": "acct-more"}},
               token(5))
        result = engine.read_codex_rollout(path, "demo", T, path.stat().st_size, prior)
        self.assertEqual(result, engine.read_codex_rollout(path, "demo", T, path.stat().st_size, {}))
        steps, creator, _ = result
        self.assertEqual(steps[1]["codexWeekReset"], T + 100)
        self.assertEqual(steps[1]["codexFiveHourReset"], T + 50)
        self.assertEqual([engine.codex_attribution_key({"codexAccountId": creator}, s) for s in steps],
                         ["acct:acct-old", "acct:acct-new", "acct:acct-third", "acct:acct-old", "acct:acct-more"])
        self.assertEqual(reset_fields({"primary": {"window_minutes": [], "resets_at": True}}), {})

    def test_out_of_order_refresh_cannot_erase_newer_switch_and_reset(self):
        a = profile("private-a", T - 50)
        b = profile("private-b", T - 1)
        early = self.switcher([a], "private-a")
        self.refresh(early, T - 10)
        sub = profile("sub", T - 1000, "", accountID="acct-old")
        cache = [{"profileID": "sub", "usage": {"fiveHourResetsAt": iso(T + 18000)}}]
        self.refresh(self.switcher([a, b, sub], cache=cache))
        saved = self.history.read_bytes()
        self.refresh(early, T - 10)
        self.assertEqual(self.history.read_bytes(), saved)
        self.assertEqual(self.resolve(T - 10), (self.a, "switch"))
        self.refresh(self.switcher([a, b, sub]))
        self.assertEqual(self.resolve(T), (self.b, "switch"))
        self.assertEqual(self.resolve(T, codexFiveHourReset=T + 18000), ("acct:acct-old", "quota"))

    def test_inactive_last_marker_cannot_extend_into_unobserved_interval(self):
        a = profile("private-a", T - 20)
        b = profile("private-b", T - 10)
        self.refresh(self.switcher([a, b], "private-a"))
        self.assertEqual(self.resolve(T - 10), (self.b, "switch"))
        self.assertEqual(self.resolve(T), ("api:miaoapi", "unresolved"))

    def test_event_and_quota_override_stale_provider_and_profile_labels_hide_ids(self):
        sub = profile("sub", T - 1000, "", accountID="acct-new")
        cache = [{"profileID": "sub", "usage": {"resetsAt": iso(T + 900)}}]
        meta = self.switcher([sub, profile("private-b", T - 100, "openai")], cache=cache)
        self.assertNotIn("private-b", json.dumps(meta))
        self.refresh(meta)
        self.assertEqual(self.resolve(T, codexProvider="openai"),
                         (api_profile_key("openai", "private-b"), "switch"))
        self.assertEqual(self.resolve(T, codexProvider=""), ("unknown", "unresolved"))
        self.assertEqual(self.resolve(T, codexWeekReset=T + 900), ("acct:acct-new", "quota"))
        self.assertEqual(self.resolve(T, codexEventAccountId="acct-test"), ("acct:acct-test", "event"))

    def test_session_and_settings_do_not_override_new_turn_or_subscription_evidence(self):
        sub = profile("sub", T - 100, "", accountID="acct-new")
        cache = [{"profileID": "sub", "usage": {"resetsAt": iso(T + 900)}}]
        self.refresh(self.switcher([sub], "sub", cache))
        path = Path(self.source)
        path.parent.mkdir(parents=True)
        def token(n, **extra):
            return {"type": "event_msg", "timestamp": iso(T - 10 + n), "payload": {
                "type": "token_count", "info": {"total_token_usage": {"total_tokens": n},
                                                "last_token_usage": {"input_tokens": 1}}, **extra}}
        rows = [
            {"type": "session_meta", "payload": {"account_id": "acct-old", "model_provider": "openai"}},
            token(1),
            {"type": "event_msg", "payload": {"type": "thread_settings_applied",
                                              "thread_settings": {"account_id": "acct-old"}}},
            token(2),
            {"type": "turn_context", "payload": {"account_id": "acct-new"}},
            token(3), {"type": "turn_context", "payload": {}},
            token(4, rate_limits={"primary": {"window_minutes": 10080, "resets_at": T + 900}})]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        steps, creator, cursor = engine.read_codex_rollout(path, "demo", T, path.stat().st_size, {})
        self.assertEqual(creator, "acct-old")
        self.assertEqual(cursor["settingsAccount"], "")
        entry = dict(self.entry, codexProvider="openai", codexAccountId=creator)
        self.assertEqual([self.resolver.resolve(entry, s) for s in steps],
                         [("acct:acct-new", method) for method in ("switch", "switch", "event", "quota")])

    def test_same_conversation_split_between_subscription_accounts(self):
        self.entry["codexProvider"] = "openai"
        self.switcher([profile("sub-a", T - 400, "", accountID="acct-old"),
                       profile("sub-b", T - 200, "", accountID="acct-new")], "sub-b")
        d = self.payload([step(T - 300), step(T - 100), step(T - 50, codexEventAccountId="acct-new")])
        row, = d["conversations"]
        self.assertEqual({x["key"]: x["totalTokens"] for x in row["codexBreakdown"]},
                         {public_account_key("acct:acct-old"): 10, public_account_key("acct:acct-new"): 20})
        self.assertEqual(d["scopes"]["codex"]["ranges"]["all"]["inferredTokens"], 20)
        self.assertEqual(d["scopes"]["codex"]["ranges"]["all"]["conversationCount"], 1)
        self.assertNotIn("acct-new", json.dumps(d))


if __name__ == "__main__":
    unittest.main()

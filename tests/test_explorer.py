"""The optional detail data must reconstruct the normal dashboard without raw IDs."""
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


class Prices(engine.PriceResolver):
    def snapshot_for(self, day):
        return self, day, day

    def imagine_rates_for(self, day):
        return engine.IMAGINE_INITIAL_RATES


class ExplorerTests(unittest.TestCase):
    now = datetime(2026, 11, 25, 0, 2, 0, 500000, tzinfo=timezone(timedelta(hours=8)))
    ep = now.timestamp()

    def step(self, ago, **extra):
        return {"k": "private-request", "t": self.ep - ago, "m": "vendor/model",
                "in": 10, "cr": 20, "cw": 5, "out": 1, **extra}

    def payload(self, entries, privacy=False, explore=True, total_from=""):
        rate = {"name": "Demo: Example", "in": 3, "cr": .3, "cw": 4, "out": 10}
        catalog = {"models": {"vendor/model": rate, "x-ai/grok-4.7": rate}}
        snapshot = {"catalog": catalog, "day": self.now.date().isoformat(),
                    "localConfig": {"privacyMode": privacy}}
        accounts = {"acct:acct-private-a": {"kind": "account", "label": "private-alias",
                                           "_used": self.ep - 50, "isActive": True,
                                           "_resets": {300: self.ep + 100}}}
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, AI_USAGE_HUB_PRIVACY="0"), \
                patch.multiple(engine, HOME=td, BASE_DIR=td, TASKS_DIR="", discover_sources=lambda: [],
                               load_codex_switcher_metadata=lambda: accounts):
            return engine.build_payload(Prices(catalog, {}), snapshot, self.now, entries,
                                        set(entries) - {"agy:past"}, include_explorer=explore,
                                        total_from=total_from)

    def fixture(self):
        return {
            "codex:private-session": {
                "title": "private-title", "sourcePath": "/private-location",
                "steps": [self.step(0, codexEventAccountId="acct-private-a", text="private-content"),
                          self.step(1, codexAccountId="acct-private-b"),
                          self.step(5, m="openai/gpt-6-sol", codexEventAccountId="acct-private-a"),
                          self.step(300, codexEventAccountId="acct-private-a"),
                          self.step(299.999, codexProvider="miaoapi"),
                          self.step(10, codexLocal=True), self.step(60, codexFiveHourReset=self.ep + 100)],
            },
            "codex:summary": {"steps": [self.step(2, k="sqlite")]},
            "codex:estimated": {"steps": [self.step(3, timeEstimated=True)]},
            "codex-profile:day": {"app": "codex", "codexProfile": {"day": "2026-11-24"},
                                  "steps": [self.step(200, profileRates=dict.fromkeys(engine.CODEX_PROFILE_METERS, 1))]},
            "claude:old": {"size": 1, "steps": [self.step(4)]},
            "dsh:one": {"steps": [self.step(6, k="init", sc=4, m="deepseek-flash",
                                            modelProvider="deepseek-account")]},
            "agy:past": {"steps": [self.step(150 * 86400)]},
            "gemini:one": {"steps": [self.step(86400.001), self.step(86400), self.step(0)]},
            "xai:group": {"steps": [self.step(19, xaiProduct="grok", m="grok-4.7-high"),
                                    self.step(22, xaiProduct="grok", m="unknown"),
                                    {"t": self.ep - 90, "m": "", "xaiProduct": "grok-imagine",
                                     "xaiMedia": {"images": 2, "videoSeconds": 4, "imageInputs": 1}}]},
            "codex:invalid": {"steps": [self.step(0, t=t, m="private-invalid",
                                                  codexEventAccountId="acct-private-invalid")
                                        for t in (self.ep + .001, -1, "bad", "nan", None, float("inf"))]},
            "unsupported:one": {"steps": [self.step(0, m="private-unsupported")]},
        }

    def test_opt_in_and_privacy(self):
        entries = self.fixture()
        for privacy in (False, True):
            data = self.payload(entries, privacy)
            self.assertNotIn("conversations", data)
            self.assertNotIn("xaiEvents", data)
            detail = data.pop("explorer")
            self.assertEqual(data, self.payload(entries, privacy, explore=False))
            self.assertNotIn("private", json.dumps(detail, allow_nan=False))
            self.assertEqual(detail["version"], 1)
            self.assertEqual(detail["utcOffsetSeconds"], 28800)
            self.assertEqual(detail["accounts"], [a["key"] for a in data["codexAccounts"]])
            self.assertEqual(detail["apps"], list(engine.APP_LABELS))
            self.assertEqual(len(detail["rows"]), 19)
            self.assertTrue(all(len(row) in (14, 18) for row in detail["rows"]))
            times = [row[0] for row in detail["rows"]]
            self.assertEqual(times, sorted(times))
            self.assertEqual(times[0], self.ep - 150 * 86400)
            self.assertTrue(detail["rows"][0][5] & 128)

    def test_codex_names_match_visible_sessions_without_raw_ids(self):
        tid = "019aaaaa-ffff-7123-8cde-123456abcdef"
        other = "019bbbbb-ffff-7123-8cde-123456abcdef"
        entries = {
            f"codex:{tid}": {"title": "private prompt", "steps": [self.step(0)]},
            f"claude:{other}": {"steps": [self.step(1)]},
        }
        with tempfile.TemporaryDirectory() as td, patch.object(engine, "codex_homes", return_value=[Path(td)]):
            detail = self.payload(entries)["explorer"]
            self.assertNotIn("sessionNames", detail)
            ref = detail["sessions"][detail["rows"][-1][4]]
            index = Path(td, "session_index.jsonl")
            records = [{"id": other, "thread_name": "wrong platform"},
                       {"id": tid, "title": "private raw title"}, {"id": [], "thread_name": "invalid"}, []]
            index.write_bytes(b"\xff\n" + b"".join(json.dumps(r).encode() + b"\n" for r in records))
            self.assertEqual(self.payload(entries)["explorer"], detail)
            with index.open("a", encoding="utf-8") as stream:
                for label in ("prior", "  核对\n   数据  ", None, {}):
                    stream.write(json.dumps({"id": tid.upper(), "thread_name": label}) + "\n")
                stream.write('{"id":')
            named = self.payload(entries)["explorer"]
            self.assertEqual(named, dict(detail, sessionNames={ref: "核对 数据"}))
            index.write_text(json.dumps({"id": tid, "thread_name": "x" * 200}), encoding="utf-8")
            self.assertEqual(self.payload(entries)["explorer"]["sessionNames"], {ref: "x" * 96})

    def test_skip_name_lookup_without_visible_public_codex_sessions(self):
        tid = "019aaaaa-ffff-7123-8cde-123456abcdef"
        entries = {f"codex:{tid}": {"steps": [self.step(0)]}}
        with patch.object(engine, "codex_homes", side_effect=AssertionError("unexpected name lookup")):
            self.assertNotIn("sessionNames", self.payload(entries, privacy=True)["explorer"])
            self.assertNotIn("explorer", self.payload(entries, explore=False))
            self.assertNotIn("sessionNames", self.payload({f"claude:{tid}": {"steps": [self.step(0)]}})["explorer"])

    def test_stable_anonymous_sessions_after_insert_and_reorder(self):
        entries = self.fixture()
        first = self.payload(entries)["explorer"]
        reordered = {"gemini:private-session": {"steps": [self.step(12)]}, **dict(reversed(entries.items()))}
        second = self.payload(reordered, privacy=True)["explorer"]

        def session_map(detail):
            sessions = detail["sessions"]
            self.assertEqual(len(sessions), len(set(sessions)))
            self.assertEqual(set(range(len(sessions))), {r[4] for r in detail["rows"] if r[4] >= 0})
            for ref in sessions:
                self.assertRegex(ref, r"^[0-9a-f]{24}$")
            return {(detail["apps"][r[1]], r[0]): sessions[r[4]] for r in detail["rows"] if r[4] >= 0}

        before, after = session_map(first), session_map(second)
        self.assertNotEqual(first["sessions"].index(before["codex", self.ep]),
                            second["sessions"].index(after["codex", self.ep]))
        self.assertNotIn(after.pop(("gemini", self.ep - 12)), first["sessions"])
        self.assertEqual(before, after)

    def test_cross_filter_and_media(self):
        detail = self.payload(self.fixture())["explorer"]
        self.assertEqual({detail["proofs"][r[6]] for r in detail["rows"]},
                         {"", "event", "session", "provider", "switch", "quota", "unresolved", "profile"})
        selected = [r for r in detail["rows"] if r[0] >= self.ep - 120.5
                    and detail["apps"][r[1]] == "codex" and r[2] >= 0
                    and detail["accounts"][r[2]] == engine.public_account_key("acct:acct-private-a")
                    and detail["models"][r[3]] == "Example"]
        self.assertEqual([r[0] for r in selected], [self.ep - 60, self.ep - 10, self.ep])
        self.assertEqual(len({r[4] for r in selected}), 1)
        self.assertEqual([r[8:12] for r in selected], [[10, 20, 5, 1]] * 3)
        self.assertAlmostEqual(sum(r[12] for r in selected), .000198)
        self.assertAlmostEqual(sum(r[13] for r in selected), .000345)
        media, missing, grok = [r for r in detail["rows"] if detail["apps"][r[1]] == "xai"]
        self.assertEqual(media[14:], [2, 4, 1, 0])
        self.assertAlmostEqual(media[12], .73)
        self.assertEqual(media[2], -1)
        self.assertEqual(media[4], -1)
        self.assertEqual(missing[5], 8)
        self.assertEqual(detail["models"][grok[3]], "Grok 4.7")
        dsh, = [r for r in detail["rows"] if detail["apps"][r[1]] == "dsh"]
        self.assertEqual(dsh[5], 2 | 16 | 32)
        self.assertEqual(dsh[7], 4)

    def assert_totals(self, rows, expected):
        for index, field in enumerate(("steps", "inputTokens", "cacheReadTokens", "cacheWriteTokens",
                                       "outputTokens", "actualUSD", "uncachedUSD"), 7):
            self.assertAlmostEqual(sum(r[index] for r in rows), expected[field], delta=.000051, msg=field)
        self.assertEqual(sum(sum(r[8:12]) for r in rows), expected["totalTokens"])
        self.assertEqual(sum(r[7] for r in rows if r[5] & 8), expected["unpricedSteps"])

    def test_all_scopes_match_dashboard(self):
        data = self.payload(self.fixture())
        detail = data["explorer"]
        all_rows = detail["rows"]
        midnight = self.now.replace(hour=0, minute=0, second=0, microsecond=0)
        thresholds = {"all": 0, "month": midnight.replace(day=1).timestamp(), "today": midnight.timestamp(),
                      "7d": midnight.timestamp() - 6 * 86400, "24h": self.ep - 86400}
        scopes = [("all", data["scopes"]["all"], all_rows)]
        for i, app in enumerate(detail["apps"]):
            scopes.append((app, data["scopes"][app], [r for r in all_rows if r[1] == i]))
        for i, account in enumerate(detail["accounts"]):
            scopes.append((account, data["codexAccountScopes"][account], [r for r in all_rows if r[2] == i]))
        for key, scope, scoped in scopes:
            recent = [r for r in scoped if r[0] > self.ep - 300 and not r[5] & 7 and sum(r[8:12])]
            self.assertEqual(sum(sum(r[8:12]) for r in recent), scope["activity"]["tokens5m"])
            self.assertEqual(sum(r[7] for r in recent), scope["activity"]["steps5m"])
            for period, start in thresholds.items():
                with self.subTest(scope=key, period=period):
                    rows = [r for r in scoped if r[0] >= start and not (period == "24h" and r[5] & 4)]
                    expected = scope["ranges"][period]
                    self.assert_totals(rows, expected)
                    self.assertEqual(len({r[4] for r in rows if r[4] >= 0}), expected["conversationCount"])
                    self.assertEqual(sum(sum(r[8:12]) for r in rows if r[5] & 64), expected["estimatedTokens"])
                    inferred = [r for r in rows if detail["proofs"][r[6]] in ("session", "quota", "switch")]
                    self.assertEqual(sum(sum(r[8:12]) for r in inferred), expected["inferredTokens"])
                    for model in expected["models"]:
                        subset = [r for r in rows if detail["models"][r[3]] == model["name"]]
                        self.assert_totals(subset, model)

    def test_compact_total_starts_at_local_midnight_only(self):
        entries = self.fixture()
        entries["codex:private-session"]["steps"].extend([
            self.step(120.5, codexEventAccountId="acct-private-a"),
            self.step(120.501, codexEventAccountId="acct-private-a"),
        ])
        original = self.payload(entries)
        start = self.now.date().isoformat()
        selected = self.payload(entries, total_from=start)
        self.assertEqual(original["totalFrom"], "")
        self.assertEqual(selected["totalFrom"], start)
        self.assertEqual(selected["ranges"], selected["scopes"]["all"]["ranges"])
        self.assertEqual(selected["explorer"], original["explorer"])
        self.assertTrue(any(row[0] < self.ep - 120.5 for row in selected["explorer"]["rows"]))
        for field in ("scopes", "codexAccountScopes"):
            for key, scope in selected[field].items():
                with self.subTest(key=key):
                    base = original[field][key]
                    self.assertEqual(scope["ranges"]["all"], base["ranges"]["today"])
                    for period in ("today", "24h", "7d", "month"):
                        self.assertEqual(scope["ranges"][period], base["ranges"][period])
                    for name in ("activity", "dailySeries", "chart7d"):
                        self.assertEqual(scope[name], base[name])
                    for name, series in scope["charts"].items():
                        if name in ("all_1d", "all_30d"):
                            today = dict(base["dailySeries"][-1], cumTokens=base["ranges"]["today"]["totalTokens"])
                            self.assertEqual(series, [today])
                        else:
                            self.assertEqual(series, base["charts"][name])

    def test_compact_total_retains_carry_before_chart_history(self):
        entries = {"agy:past": {"steps": [self.step(days * 86400) for days in (180, 150, 120, 60, 29, 0)]}}
        original = self.payload(entries)
        for days, full, recent, initial in [(151, 5, 2, 2), (120, 4, 2, 1), (30, 2, 2, 0), (28, 1, 1, 0)]:
            with self.subTest(days=days):
                start = (self.now.date() - timedelta(days=days)).isoformat()
                result = self.payload(entries, total_from=start)
                scope = result["scopes"]["all"]
                self.assertEqual(scope["dailySeries"], original["scopes"]["all"]["dailySeries"])
                self.assertEqual(scope["ranges"]["all"]["totalTokens"], 36 * full)
                series = scope["charts"]["all_1d"]
                self.assertEqual(len(series), min(days + 1, 121))
                self.assertEqual(series[0]["cumTokens"], 36 * initial)
                self.assertEqual(series[-1]["cumTokens"], 36 * full)
                self.assertEqual(scope["charts"]["all_30d"][-1]["cumTokens"], 36 * recent)

    def test_compact_total_date_validation(self):
        for value in (None, False, 20260101, "", "2024-02-30", "2025-02-29", "20261122",
                      "2026-1-1", "2026-11-25 ", "2026-W01-1", "2026-11-25T10:01"):
            self.assertEqual(engine.total_start(value, self.now.tzinfo), ("", 0.0))
        self.assertEqual(engine.total_start("2024-02-29", self.now.tzinfo)[0], "2024-02-29")
        self.assertEqual(engine.total_start("2026-11-25", self.now.tzinfo)[1], self.ep - 120.5)
        future = self.payload(self.fixture(), total_from="2026-11-26")
        self.assertEqual(future["ranges"]["all"]["totalTokens"], 0)
        self.assertEqual(future["scopes"]["all"]["charts"]["all_1d"], [])
        self.assertGreater(future["ranges"]["today"]["totalTokens"], 0)

    def test_cli_switch_in_isolated_directory(self):
        with tempfile.TemporaryDirectory() as td:
            env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR") if k in os.environ}
            env.update(HOME=td, USERPROFILE=td, AI_USAGE_HUB_DATA_DIR=td, AI_USAGE_HUB_OFFLINE="1")

            def run(*args):
                command = [sys.executable, "-I", "-B", str(ROOT / "engine.py"), *args]
                return json.loads(subprocess.check_output(command, env=env, cwd=td))

            # Reproduce a Western Windows pipe on every platform.
            legacy = ("import runpy,sys; sys.stdout.reconfigure(encoding='cp1252'); "
                      "sys.argv.pop(0); runpy.run_path(sys.argv[0], run_name='__main__')")
            raw = subprocess.check_output([sys.executable, "-I", "-B", "-c", legacy,
                                           str(ROOT / "engine.py"), "--cli"], env=env, cwd=td)
            self.assertIn("全平台总计", raw.decode("utf-8"))
            self.assertNotIn("explorer", run())
            self.assertEqual(run("--explorer")["explorer"]["rows"], [])
            ledger = {"version": 2, "conversations": {"agy:private-id": {"steps": [self.step(0, t=1700000000.125)]}}}
            Path(td, "usage_ledger_v2.json").write_text(json.dumps(ledger), encoding="utf-8")
            row, = run("--explorer")["explorer"]["rows"]
            self.assertEqual(row[0], 1700000000.125)
            self.assertEqual(row[7:12], [1, 10, 20, 5, 1])
            custom = run("--total-from", "2024-01-01", "--explorer")
            self.assertEqual(custom["totalFrom"], "2024-01-01")
            self.assertEqual(custom["ranges"]["all"]["totalTokens"], 0)
            self.assertEqual(custom["explorer"]["rows"], [row])
            for tail in ([], ["2024-02-31"]):
                normal = run("--total-from", *tail)
                self.assertEqual(normal["totalFrom"], "")
                self.assertEqual(normal["ranges"]["all"]["totalTokens"], 36)
            command = [sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "engine.py"), "--total-from", "2024-01-01"]
            report = subprocess.check_output([*command, "--export-html"], env=env, cwd=td)
            self.assertIn("36 Tokens", Path(report.decode("utf-8").strip()).read_text(encoding="utf-8"))
            self.assertIn(b"Token=36", subprocess.check_output([*command, "--cli"], env=env, cwd=td))

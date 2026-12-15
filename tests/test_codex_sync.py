"""Exercise migrations, fallbacks and archived copies through the actual scanner."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine

THREAD = "11111111-2222-3333-4444-555555555555"
PART = "11111111-2222-3333-4444-666666666666"
BASE_KEY, PART_KEY = "codex:" + THREAD, "codex:" + PART
OLD_KEY = "codex:" + THREAD[-12:] + "_" + PART


def rollout(count, account="acct-demo", provider="openai", inherited=False):
    meta = {"creator_account_id": account, "model_provider": provider}
    if inherited:
        meta["subagent_history_start_ordinal"] = 2
    event = {"type": "event_msg", "timestamp": "2026-01-02T01:00:00.123Z",
             "payload": {"type": "token_count", "info": {
                 "total_token_usage": {"total_tokens": count},
                 "last_token_usage": {"input_tokens": count}}}}
    return json.dumps({"type": "session_meta", "payload": meta}) + "\n" + json.dumps(event) + "\n"


class CodexSyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        sessions = root / "sessions"
        sessions.mkdir()
        self.base = sessions / f"rollout-2026-01-02T01-00-00-{THREAD}.jsonl"
        self.part = sessions / f"rollout-2026-01-02T01-00-00-{THREAD}_{PART}.jsonl"
        self.metadata = {}
        self.ledger = {}
        mocks = patch.multiple(engine, codex_homes=lambda: [root], codex_thread_metadata=lambda _: self.metadata)
        mocks.start()
        self.addCleanup(mocks.stop)

    def scan(self):
        live = set()
        self.changed = engine.sync_codex_entries(self.ledger, live)
        self.view, self.live = engine.codex_thread_view(self.ledger, live)
        self.ledger = json.loads(json.dumps(self.ledger))

    def add_db_total(self):
        self.metadata[THREAD] = {"title": "demo", "tokens": 5000, "updated": 1767315600,
                                 "account_id": "acct-metadata", "provider": "openai", "model": "demo"}

    def test_legacy_duplicate_is_repaired_once_and_archived_parts_stay_grouped(self):
        self.base.write_text(rollout(20))
        self.part.write_text(rollout(30, "acct-two"))
        self.scan()
        self.ledger[OLD_KEY] = dict(self.ledger[PART_KEY], id=OLD_KEY)
        del self.ledger[PART_KEY]["codexThreadId"]
        self.ledger["codex:unrelated"] = {"app": "codex", "steps": [{"k": "0", "in": 99}]}
        self.part.unlink()
        self.scan()
        self.assertTrue(self.changed)
        self.assertNotIn(OLD_KEY, self.ledger)
        self.assertEqual(set(self.view), {BASE_KEY, "codex:unrelated"})
        self.assertEqual(self.live, {BASE_KEY})
        steps = self.view[BASE_KEY]["steps"]
        self.assertEqual({s["codexAccountId"]: s["in"] for s in steps}, {"acct-two": 30, "acct-demo": 20})
        self.assertNotIn("codexAccountId", self.ledger[PART_KEY]["steps"][0])
        self.base.unlink()
        self.scan()
        self.assertFalse(self.changed)
        self.assertFalse(self.live)
        self.assertEqual(self.view[BASE_KEY]["steps"], steps)

    def test_legacy_id_without_source_path_migrates_when_file_is_present(self):
        self.ledger[OLD_KEY] = {"id": OLD_KEY, "app": "codex", "steps": [{"k": "0", "in": 123}]}
        self.part.write_text(rollout(30, provider="openrouter"))
        self.scan()
        self.assertEqual(set(self.ledger), {PART_KEY})
        self.assertEqual(set(self.view), {BASE_KEY})
        entry = self.view[BASE_KEY]
        self.assertEqual(engine.codex_attribution_key(entry, entry["steps"][0]), "api:openrouter")
        self.assertEqual(entry["steps"][0]["in"], 30)
        self.scan()
        self.assertFalse(self.changed)

    def test_sqlite_history_never_adds_to_detailed_parts(self):
        self.add_db_total()
        self.scan()
        self.assertEqual(self.view[BASE_KEY]["steps"][0]["k"], "sqlite")
        self.part.write_text(rollout(50))
        self.scan()
        self.assertEqual([s["in"] for s in self.view[BASE_KEY]["steps"]], [50])
        self.assertEqual(self.live, {BASE_KEY})
        self.part.unlink()
        self.scan()
        self.assertFalse(self.changed)
        self.assertEqual([s["in"] for s in self.view[BASE_KEY]["steps"]], [50])

    def test_inherited_only_usage_replaces_obsolete_snapshot_and_blocks_db(self):
        for target in (self.base, self.part):
            with self.subTest(target=target.name):
                self.ledger = {}
                self.add_db_total()
                self.scan()
                target.write_text(rollout(90, inherited=True))
                self.scan()
                self.assertFalse(any(r["steps"] for r in self.view.values()))
                self.scan()
                self.assertFalse(self.changed)
                target.unlink()
                self.scan()
                self.assertFalse(any(r["steps"] for r in self.view.values()))

    def test_empty_file_and_failed_decompression_preserve_known_steps(self):
        self.base.write_text(rollout(10))
        self.scan()
        original = self.ledger.copy()
        self.base.write_text("")
        self.scan()
        self.assertEqual(self.ledger, original)
        self.base.unlink()
        compressed = self.base.with_suffix(".jsonl.zst")
        compressed.write_bytes(b"truncated")
        with patch.object(engine, "open_zstd_text", side_effect=EOFError):
            self.scan()
        self.assertEqual(self.ledger, original)
        self.assertFalse(self.changed)

    def test_replacing_rollout_does_not_inherit_an_old_account(self):
        self.base.write_text(rollout(10))
        self.scan()
        self.base.write_text(rollout(200, account="", provider=""))
        self.scan()
        record = self.view[BASE_KEY]
        self.assertEqual(engine.codex_attribution_key(record, record["steps"][0]), "unknown")

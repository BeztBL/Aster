"""Codex spawn trees over the same usage rows. All logs and databases are synthetic."""
from contextlib import closing, ExitStack
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engine


TASK, CHILD, LEAF, PART, FORK = (str(UUID(int=i)) for i in range(10, 15))


def ref(tid):
    return hashlib.sha256(("codex\0codex:" + tid).encode()).hexdigest()[:24]


def spawn(parent):
    return {"subagent": {"thread_spawn": {"parent_thread_id": parent}}}


def header(parent=None, **fields):
    if parent:
        fields["source"] = spawn(parent)
    return json.dumps({"type": "session_meta", "payload": fields}) + "\n"


def usage(tokens, total=None):
    info = {"total_token_usage": {"total_tokens": total or tokens},
            "last_token_usage": {"input_tokens": tokens}}
    return json.dumps({"timestamp": "2026-06-01T12:00:00Z", "type": "event_msg",
                       "payload": {"type": "token_count", "info": info}}) + "\n"


class SessionTreeTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.db = self.home / "state_5.sqlite"
        self.ledger = {}
        stack.enter_context(patch.dict(os.environ, AI_USAGE_HUB_PRIVACY="0"))
        stack.enter_context(patch.multiple(
            engine, HOME=str(self.home), BASE_DIR=str(self.home), TASKS_DIR="",
            codex_homes=lambda: [self.home], discover_sources=lambda: [],
            load_codex_switcher_metadata=lambda: {}))

    def log(self, tid, text, archived=False, ext=""):
        folder = self.home / ("archived_sessions" if archived else "sessions")
        folder.mkdir(exist_ok=True)
        path = folder / f"rollout-{tid}.jsonl{ext}"
        path.write_bytes(text.encode())
        return path

    def scan(self, privacy=False):
        live = set()
        self.changed = engine.sync_codex_entries(self.ledger, live)
        self.ledger = json.loads(json.dumps(self.ledger))
        view, live = engine.codex_thread_view(self.ledger, live)
        now = datetime(2026, 6, 2, tzinfo=timezone.utc)
        prices = {"catalog": {}, "day": "2026-06-02", "localConfig": {"privacyMode": privacy}}
        self.payload = engine.build_payload(engine.PriceResolver({}, {}), prices, now, view, live,
                                            include_explorer=True)
        return self.payload["explorer"]

    def totals(self, explorer):
        totals = {}
        for row in explorer["rows"]:
            key = explorer["sessions"][row[4]]
            totals[key] = totals.get(key, 0) + sum(row[8:12])
        self.assertEqual(sum(totals.values()), self.payload["scopes"]["all"]["ranges"]["all"]["totalTokens"])
        return totals

    def test_spawn_tree_rollup_never_adds_rows_or_inherited_usage(self):
        self.log(TASK, header() + usage(1000))
        child = header(TASK.upper(), subagent_history_start_ordinal=3) + header(FORK) + usage(1000)
        child += usage(1000) + usage(400, 1400)
        self.log(CHILD, child)
        self.log(CHILD, child, archived=True)
        self.log(f"{CHILD}_{PART}", header() + usage(25), archived=True)
        self.log(LEAF, header(CHILD) + usage(60))
        self.log(FORK, header(forked_from_id=TASK, parent_thread_id=TASK) + usage(14))
        result = self.scan()
        self.assertEqual(result["sessionParents"], {ref(CHILD): ref(TASK), ref(LEAF): ref(CHILD)})
        self.assertEqual(self.totals(result), {ref(TASK): 1000, ref(CHILD): 425, ref(LEAF): 60, ref(FORK): 14})
        self.assertEqual(len(result["rows"]), 5)
        self.assertEqual(result, self.scan())
        self.assertFalse(self.changed)

    def test_legacy_ledger_reads_only_headers_once_and_keeps_append_checkpoint(self):
        path = self.log(CHILD, header(TASK) + usage(60), archived=True)
        self.log(TASK, header() + usage(10))
        expected = self.scan()
        for entry in self.ledger.values():
            entry.pop("codexParentId")
            entry["codexCursor"].pop("spawnParent")
        with patch.object(engine, "read_codex_rollout", side_effect=AssertionError("full rescan")):
            self.assertEqual(expected, self.scan())
            self.assertTrue(self.changed)
            with patch.object(engine, "_header_spawn", side_effect=AssertionError("second header read")):
                self.assertEqual(expected, self.scan())
                self.assertFalse(self.changed)
        with path.open("ab") as stream:
            stream.write(usage(42, 102).encode())
        result = self.scan()
        self.assertEqual(result["sessionParents"], {ref(CHILD): ref(TASK)})
        self.assertEqual(self.totals(result), {ref(TASK): 10, ref(CHILD): 102})
        path.unlink()
        self.assertEqual(self.scan()["sessionParents"], result["sessionParents"])

    def test_compressed_archive_legacy_and_new(self):
        self.log(CHILD, "mock", archived=True, ext=".zst")
        text = header(TASK) + usage(44)
        with patch.object(engine, "open_zstd_text", side_effect=lambda _: io.StringIO(text)):
            detail = self.scan()
            self.assertEqual(detail["sessionParents"], {ref(CHILD): ref(TASK)})
            self.ledger["codex:" + CHILD].pop("codexParentId")
            self.ledger["codex:" + CHILD].pop("codexCursor")
            self.assertEqual(self.scan(), detail)
            self.assertEqual(self.scan(), detail)
            self.assertFalse(self.changed)

    def test_known_db_sources_skip_archive_decoders_but_unknown_sources_use_header(self):
        sources = [(TASK, "vscode"), (FORK, "cli"), (PART, json.dumps({"subagent": {"other": "review"}})),
                   (CHILD, json.dumps(spawn(TASK))), (LEAF, "{invalid")]
        for tid, _ in sources:
            self.log(tid, "mock", archived=True, ext=".zst")
        with patch.object(engine, "open_zstd_text", side_effect=lambda _: io.StringIO(header() + usage(10))):
            self.scan()
        for entry in self.ledger.values():
            entry.pop("codexParentId")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE threads(id, source)")
            db.executemany("INSERT INTO threads VALUES (?,?)", sources)
        with patch.object(engine, "open_zstd_text", return_value=io.StringIO(header(CHILD))) as decode:
            result = self.scan()
            self.assertEqual(result["sessionParents"], {ref(CHILD): ref(TASK), ref(LEAF): ref(CHILD)})
            self.assertEqual(self.scan(), result)
            self.assertFalse(self.changed)
            decode.assert_called_once()
            self.assertIn(LEAF, decode.call_args.args[0])

    def test_database_edges_survive_missing_rollouts_and_invisible_ancestors(self):
        self.log(LEAF, header() + usage(99))
        self.scan()
        (self.home / "sessions" / f"rollout-{LEAF}.jsonl").unlink()
        self.ledger["codex:" + LEAF].pop("codexParentId")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE threads(id, tokens_used, updated_at, source, attached_thread_parent_id)")
            db.executemany("INSERT INTO threads VALUES (?,?,1780315200,?,?)", [
                (LEAF, 700, json.dumps(spawn(CHILD)), None),
                (FORK, 16, "not JSON", TASK),
                (PART, 28, json.dumps(spawn(TASK)), None)])
            db.execute("CREATE TABLE thread_spawn_edges(child_thread_id, parent_thread_id, status)")
            db.execute("INSERT INTO thread_spawn_edges VALUES (?, ?, 'closed')", (CHILD, TASK))
        (self.home / "session_index.jsonl").write_text(
            json.dumps({"id": TASK, "thread_name": "Sample task"}) + "\n", encoding="utf-8")
        detail = self.scan()
        self.assertEqual(detail["sessionNames"], {ref(TASK): "Sample task"})
        self.assertEqual(detail["sessionParents"], {ref(LEAF): ref(CHILD), ref(CHILD): ref(TASK), ref(PART): ref(TASK)})
        self.assertEqual(self.totals(detail), {ref(LEAF): 99, ref(FORK): 16, ref(PART): 28})
        self.db.unlink()
        private = self.scan(privacy=True)
        self.assertEqual(private["sessionParents"], detail["sessionParents"])
        for text in [TASK, CHILD, LEAF, PART, FORK, "Sample task", "sessionNames"]:
            self.assertNotIn(text, json.dumps(private))

    def test_inherited_only_child_links_grandchild_without_db_recount(self):
        self.log(TASK, header() + usage(500))
        self.log(CHILD + "_" + PART, header(TASK, subagent_history_start_ordinal=2) + usage(500))
        self.log(LEAF, header(CHILD) + usage(35))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE threads(id, tokens_used, updated_at)")
            db.execute("INSERT INTO threads VALUES (?,500,1780315200)", (CHILD,))
        detail = self.scan()
        self.assertEqual(detail["sessionParents"], {ref(LEAF): ref(CHILD), ref(CHILD): ref(TASK)})
        self.assertEqual(self.totals(detail), {ref(TASK): 500, ref(LEAF): 35})

    def test_bad_links_and_cycles_cannot_hide_or_duplicate_usage(self):
        for child, parent in [(TASK, CHILD), (CHILD, TASK), (LEAF, CHILD), (PART, PART), (FORK, {"id": 1})]:
            self.log(child, header(parent) + usage(7))
        detail = self.scan()
        self.assertEqual(detail["sessionParents"], {ref(LEAF): ref(CHILD)})
        self.assertEqual(sum(self.totals(detail).values()), 35)

    def test_agent_labels_select_only_known_fields_and_prefer_explicit_names(self):
        self.log(CHILD, header(TASK, agent_nickname="Kepler", agent_path="/root/release_pages") + usage(10))
        source = spawn(CHILD)
        source["subagent"]["thread_spawn"].update(agent_nickname="Euler", agent_path="/root/first/euler",
                                                  prompt="sensitive question")
        self.log(LEAF, header(source=source) + usage(4))
        self.log(PART, header(TASK, agent_nickname=LEAF, agent_path="/etc/passwd") + usage(11))
        self.log(FORK, header(agent_nickname="Hidden", agent_path="/root/missing") + usage(22))
        detail = self.scan()
        self.assertEqual(detail["sessionNames"], {ref(CHILD): "Kepler · release_pages", ref(LEAF): "Euler"})
        self.assertNotIn("sensitive question", json.dumps(detail))
        (self.home / "session_index.jsonl").write_text(
            json.dumps({"id": LEAF, "thread_name": "Custom name"}) + "\n", encoding="utf-8")
        self.assertEqual(self.scan()["sessionNames"][ref(LEAF)], "Custom name")
        private = self.scan(privacy=True)
        self.assertNotIn("sessionNames", private)
        self.assertNotIn("Kepler", json.dumps(private))

    def test_database_label_from_columns_and_encoded_source(self):
        source = spawn(TASK)
        source["subagent"]["thread_spawn"].update(agent_nickname="Noether", agent_path="/root/tree")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE threads(id, tokens_used, updated_at, source, agent_nickname, agent_path)")
            db.executemany("INSERT INTO threads VALUES (?,63,1780315200,?,?,?)", [
                (CHILD, json.dumps(source), None, None),
                (LEAF, json.dumps(spawn(CHILD)), "Curie", "/root/tree/test_ui")])
        names = {ref(CHILD): "Noether · tree", ref(LEAF): "Curie · test_ui"}
        self.assertEqual(self.scan()["sessionNames"], names)
        self.assertEqual(self.scan()["sessionNames"], names)
        self.assertFalse(self.changed)
        self.assertNotIn("sessionNames", self.scan(privacy=True))


if __name__ == "__main__":
    unittest.main()

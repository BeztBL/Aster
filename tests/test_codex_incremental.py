import io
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


def event(kind, **payload):
    return (json.dumps({"type": kind, "timestamp": "2026-01-02T03:04:05.123Z",
                        "payload": payload}, ensure_ascii=False) + "\n").encode()


def usage(total, **overrides):
    last = {"input_tokens": 100, "cached_input_tokens": 60, "cache_write_input_tokens": 5,
            "output_tokens": 20, "reasoning_output_tokens": 10, **overrides}
    return event("event_msg", type="token_count", info={
        "total_token_usage": {"total_tokens": total}, "last_token_usage": last,
    })


class IncrementalCodexTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "rollout.jsonl"

    def scan(self, previous=None, size=None, mtime=123):
        if size is None:
            size = self.path.stat().st_size
        steps, account, cursor = engine.read_codex_rollout(
            str(self.path), "default", mtime, size, previous or {},
        )
        # Recreate the macOS host's new Python process on every poll.
        return json.loads(json.dumps({
            "sourcePath": str(self.path), "size": size, "steps": steps,
            "codexRolloutAccountId": account, "codexCursor": cursor,
        }))

    def append(self, data):
        with self.path.open("ab") as stream:
            stream.write(data)

    def test_append_reads_only_suffix_and_preserves_attribution(self):
        self.path.write_bytes(
            event("session_meta", creator_account_id="acct-abc", model_provider="openai")
            + event("turn_context", model="first") + usage(120)
            + event("response_item", text="Private content" * 10_000)
            + event("event_msg", type="thread_settings_applied",
                    thread_settings={"model_provider_id": "openrouter"})
            + event("turn_context", model="second")
        )
        before = self.scan()
        self.assertNotIn("Private content", json.dumps(before))
        delta = usage(120) + usage(240)  # First row repeats the last snapshot.
        self.append(delta)
        with patch.object(engine, "_codex_complete_lines", wraps=engine._codex_complete_lines) as scan:
            resumed = self.scan(before)
            self.assertEqual(scan.call_args.args[1], len(delta))
        self.assertEqual(resumed, self.scan())
        self.assertEqual(len(before["steps"]), 1)
        self.assertEqual(resumed["codexRolloutAccountId"], "acct-abc")
        self.assertEqual([(s["k"], s["m"], s["codexProvider"]) for s in resumed["steps"]],
                         [("0", "first", "openai"), ("1", "second", "openrouter")])
        self.assertEqual([resumed["steps"][1][k] for k in ("in", "cr", "cw", "out")],
                         [35, 60, 5, 20])

    def test_partial_utf8_line_and_missing_newline_are_replayed_once(self):
        data = event("turn_context", model="第二个")
        self.path.write_bytes(usage(120) + data + usage(240))
        # The writer has grown the file since the directory walk.
        before = self.scan(size=len(usage(120)) + data.index("第".encode()) + 1)
        self.assertEqual(before["codexCursor"]["offset"], len(usage(120)))
        last = self.scan(before, size=self.path.stat().st_size - 1)
        self.assertEqual([s["m"] for s in last["steps"]], ["default", "第二个"])
        self.append(usage(240) + usage(360))
        after = self.scan(last)
        self.assertEqual(after, self.scan())
        self.assertEqual(len(after["steps"]), 3)

    def test_truncation_rewrite_and_corrupt_cursor_trigger_full_read(self):
        self.path.write_bytes(usage(120) + usage(240))
        before = self.scan()
        self.path.write_bytes(usage(321))
        shorter = self.scan(before)
        self.assertEqual(shorter, self.scan())
        self.path.write_bytes(event("turn_context", model="changed") + usage(345))
        replaced = self.scan(shorter)
        self.assertEqual(replaced, self.scan())
        self.assertEqual(replaced["steps"][0]["m"], "changed")
        replaced["codexCursor"]["offset"] = 10**10
        self.append(usage(490))
        self.assertEqual(self.scan(replaced), self.scan())
        with self.assertRaises(EOFError):
            self.scan(size=self.path.stat().st_size + 1)

    def test_rewrite_with_unchanged_header_and_tail_and_atomic_replacement(self):
        padding = event("response_item", text="." * 16_384)
        self.path.write_bytes(padding + usage(120) + padding)
        old = self.scan()
        self.path.write_bytes(padding + usage(121, input_tokens=101) + padding + usage(241))
        rewritten = self.scan(old)
        self.assertEqual(rewritten, self.scan())
        self.assertEqual(rewritten["steps"][0]["in"], 36)
        # A different file can have identical sampled regions at the old size.
        replacement = self.path.with_suffix(".new")
        replacement.write_bytes(self.path.read_bytes() + usage(361))
        replacement.replace(self.path)
        with patch.object(engine, "_codex_complete_lines", wraps=engine._codex_complete_lines) as scan:
            self.scan(rewritten)
            self.assertEqual(scan.call_args.args[1], self.path.stat().st_size)

    def test_inherited_snapshots_are_not_child_activity(self):
        prefix = (
            event("session_meta", model_provider="openai", creator_account_id="acct-child",
                  subagent_history_start_ordinal=5)
            + event("session_meta", model_provider="openrouter", creator_account_id="acct-parent",
                    subagent_history_start_ordinal=100)
            + event("response_item", text="parent context")
        )
        self.path.write_bytes(prefix)
        before = self.scan()
        self.assertEqual(before["codexCursor"]["historyRemaining"], 2)
        self.append(event("turn_context", model="parent") + usage(960))
        inherited = self.scan(before)
        self.assertEqual(inherited, self.scan())
        self.assertEqual(inherited["steps"], [])
        self.assertTrue(inherited["codexCursor"]["inheritedUsage"])
        self.append(usage(960) + usage(1080) + event("turn_context", model="child") + usage(1200))
        after = self.scan(inherited)
        self.assertEqual(after, self.scan())
        self.assertEqual(after["codexRolloutAccountId"], "acct-child")
        self.assertEqual([(s["m"], s["codexProvider"]) for s in after["steps"]],
                         [("default", "openai"), ("child", "openai")])

    def test_compressed_inherited_only_fork_and_external_history_base(self):
        history = event("session_meta", subagent_history_start_ordinal=2) + usage(120)
        with patch.object(engine, "open_zstd_text", return_value=io.StringIO(history.decode())):
            steps, _, cursor = engine.read_codex_rollout("child.jsonl.zst", "default", 123, 60, {})
        self.assertEqual(steps, [])
        self.assertEqual(cursor, {"inheritedUsage": True})
        # A separate history_base refers to records in another file.
        self.path.write_bytes(event("session_meta", history_base={"end_ordinal_exclusive": 500})
                              + usage(3000))
        self.assertEqual(len(self.scan()["steps"]), 1)

    def test_partial_history_marker_and_token_event_at_boundary(self):
        self.path.write_bytes(event("session_meta", subagent_history_start_ordinal=3)
                              + event("response_item", text="context") + usage(120)[:-1])
        before = self.scan()
        self.assertEqual(before["steps"], [])
        self.assertTrue(before["codexCursor"]["inheritedUsage"])
        self.append(b"\n" + usage(240))
        after = self.scan(before)
        self.assertEqual(after, self.scan())
        self.assertEqual(len(after["steps"]), 1)

    def test_event_times_normalize_fractional_seconds_and_keep_estimates_stable(self):
        def timed(total, timestamp):
            row = json.loads(usage(total))
            row["timestamp"] = timestamp
            return (json.dumps(row) + "\n").encode()

        self.path.write_bytes(
            timed(120, "2026-01-02T03:04:05.1Z")
            + timed(240, "2026-01-02T11:04:05.123987654+08:00")
            + timed(360, "unavailable") + timed(480, None)
        )
        before = self.scan(mtime=123)
        self.assertEqual([s["t"] for s in before["steps"]], [1767323045.1, 1767323045.123, 123, 123])
        self.assertEqual([s.get("timeEstimated", False) for s in before["steps"]],
                         [False, False, True, True])
        self.append(timed(600, 12345))
        after = self.scan(before, mtime=456)
        self.assertEqual(after["steps"][:-1], before["steps"])
        self.assertTrue(after["steps"][-1]["timeEstimated"])
        self.assertEqual(after["steps"][-1]["t"], 456)

    def test_bad_counts_do_not_block_a_valid_snapshot(self):
        self.path.write_bytes(
            usage(120, output_tokens=-1) + usage(120, cached_input_tokens=150)
            + usage(120, input_tokens="invalid") + usage(120, output_tokens=float("inf"))
            + event("turn_context", model={"bad": 1}) + usage(120)
        )
        steps, _ = engine.parse_codex_rollout(self.path, "default", 123)
        self.assertEqual([(s["m"], s["out"]) for s in steps], [("default", 20)])

    def test_compressed_rollouts_are_fully_reparsed(self):
        self.path.write_bytes(usage(120))
        previous = self.scan()
        with patch.object(engine, "open_zstd_text", return_value=io.StringIO(usage(240).decode())):
            steps, account, cursor = engine.read_codex_rollout("sample.jsonl.zst", "new", 123, 80, previous)
        self.assertEqual([s["m"] for s in steps], ["new"])
        self.assertEqual(account, "")
        self.assertIsNone(cursor)


if __name__ == "__main__":
    unittest.main()

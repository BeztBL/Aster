"""Codex source labels must agree across the dashboard and HTML details."""
from datetime import datetime, timezone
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


class CodexLabelTests(unittest.TestCase):
    def test_same_provider_labels_survive_reordering_export_and_masking(self):
        now = datetime(2026, 2, 20, 12, tzinfo=timezone.utc)
        t = now.timestamp()
        keys = sorted(engine.api_profile_key("miaoapi", pid) for pid in ("fixture-a", "fixture-b"))
        profiles = {key: {"kind": "api", "apiProvider": "miaoapi", "label": "Team",
                          "_used": t - (2 - i) * 60, "isActive": i == 1}
                    for i, key in enumerate(keys)}
        entries = {"codex:one": {"codexProvider": "miaoapi", "steps": [
            {"k": str(i), "t": t - 90 + 60 * i, "m": "example", "in": 10 + i, "codexLocal": True}
            for i in range(2)]}}

        def payload(metadata, private=False):
            config = {"catalog": {}, "day": now.date().isoformat(), "localConfig": {"privacyMode": private}}
            with patch.object(engine, "load_codex_switcher_metadata", return_value=metadata):
                return engine.build_payload(engine.PriceResolver({}, {}), config, now, entries, set(entries),
                                            include_conversations=True)

        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, AI_USAGE_HUB_PRIVACY="0"), patch.multiple(
                engine, BASE_DIR=root, HOME=root, TASKS_DIR="", discover_sources=lambda: [],
                REPORT_HTML_PATH=os.path.join(root, "report.html")):
            for metadata in (profiles, dict(reversed(list(profiles.items())))):
                data = payload(metadata)
                expected = {key: f"Team · {i}" for i, key in enumerate(keys, 1)}
                for field in ("label", "labelEn"):
                    self.assertEqual({a["key"]: a[field] for a in data["codexAccounts"]}, expected)
                row, = data["conversations"]
                self.assertEqual({a["key"]: a["label"] for a in row["codexBreakdown"]}, expected)
                report = Path(engine.write_html_report(data)).read_text(encoding="utf-8")
                self.assertIn("Team · 1 · 10 tokens", report)
                self.assertIn("Team · 2 · 11 tokens", report)
            private = payload(profiles, private=True)
            self.assertEqual([a["label"] for a in private["codexAccounts"]], ["API 1", "API 2"])
            reserved = {"acct:acct-test": {"kind": "account", "label": "Team · 1", "labelEn": "Other"}}
            items = payload({**profiles, **reserved})["codexAccounts"]
            self.assertEqual([a["label"] for a in items], ["Team · 2", "Team · 3", "Team · 1"])
            self.assertEqual([a["labelEn"] for a in items], ["Team · 1", "Team · 2", "Other"])


if __name__ == "__main__":
    unittest.main()

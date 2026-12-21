import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime

from scripts import scan_usage as scanner
from tests.fixtures import AGENTS, CONFIG_ONLY, PRIVATE_MARKER, build_fixture


class SimulationTests(unittest.TestCase):
    def scan(self, home):
        with patch.object(Path, "home", return_value=home), patch.dict(os.environ, {"APPDATA": ""}):
            return scanner.generate_report()

    def test_every_supported_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            build_fixture(home, datetime.now(scanner.LOCAL_TZ))
            report = self.scan(home)
            agents = {a["agent"]: a for a in report["agents"]}
            self.assertEqual(set(agents), AGENTS)
            for agent, stats in agents.items():
                with self.subTest(agent=agent):
                    self.assertTrue(stats["detected"])
                    self.assertEqual(stats["sessions_30d"], 0 if agent in CONFIG_ONLY else 1)
            self.assertEqual(agents["antigravity"]["sessions_90d"], 2)
            self.assertEqual(agents["antigravity"]["assistant_turns_30d"], 4)
            self.assertEqual(agents["codex"]["user_messages_30d"], 1)
            self.assertEqual(agents["codex"]["tool_calls_30d"], 1)
            self.assertIsNone(agents["cursor"]["tokens_30d"])
            self.assertIsNone(agents["cursor"]["gtv_30d_usd"])
            self.assertEqual(len(report["summary"]["daily_30d"]), 30)
            self.assertEqual(len(report["summary"]["daily_90d"]), 90)
            for content in (json.dumps(report), scanner.render_html(report)):
                self.assertNotIn(PRIVATE_MARKER, content)
                self.assertNotIn(str(home), content)

    def test_empty_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = self.scan(Path(tmp))
            self.assertEqual(report["agents"], [])
            self.assertEqual(report["summary"]["total_sessions_30d"], 0)

    def test_antigravity_cli_takes_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            build_fixture(home, datetime.now(scanner.LOCAL_TZ))
            desktop = home / ".gemini/antigravity"
            cli = home / ".gemini/antigravity-cli"
            cli.mkdir()
            (cli / "conversation_summaries.db").write_bytes((desktop / "conversation_summaries.db").read_bytes())
            agent = next(a for a in self.scan(home)["agents"] if a["agent"] == "antigravity")
            self.assertEqual(agent["display_name"], "Antigravity CLI")
            self.assertEqual(agent["sessions_30d"], 1)

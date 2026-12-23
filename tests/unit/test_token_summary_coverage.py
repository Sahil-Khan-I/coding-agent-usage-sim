from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path

from scanner.adapters.base import DiscoveryContext
from scanner.adapters.registry import scan_all
from scanner.analysis.phase3 import get_activity_calendar, get_day_drilldown
from scanner.analysis.queries import get_agents_comparison, get_overview
from scanner.schemas import UsageEvent
from scanner.storage.sqlite_store import SQLiteStore
from tests.fixtures import isolate_agent_path_overrides


def _epoch(value: str) -> int:
    return int(dt.datetime.fromisoformat(value).replace(tzinfo=dt.timezone.utc).timestamp())


def test_codex_session_summary_tokens_are_counted_without_fabricated_breakdown(
    tmp_path: Path,
    monkeypatch,
) -> None:
    isolate_agent_path_overrides(monkeypatch)
    home = tmp_path / "home"
    codex_root = home / ".codex"
    codex_root.mkdir(parents=True)

    con = sqlite3.connect(codex_root / "state_5.sqlite")
    con.execute(
        """
        CREATE TABLE threads (
            id TEXT PRIMARY KEY,
            rollout_path TEXT,
            created_at INTEGER,
            updated_at INTEGER,
            model_provider TEXT,
            cwd TEXT,
            tokens_used INTEGER,
            archived INTEGER,
            model TEXT
        )
        """
    )
    con.executemany(
        "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "november-a",
                "/missing/november-a.jsonl",
                _epoch("2026-11-05T10:00:00+00:00"),
                _epoch("2026-11-05T11:00:00+00:00"),
                "openai",
                None,
                1_100_000_000,
                0,
                "gpt-5.4",
            ),
            (
                "november-b",
                "/missing/november-b.jsonl",
                _epoch("2026-11-17T10:00:00+00:00"),
                _epoch("2026-11-17T11:00:00+00:00"),
                "openai",
                None,
                250_000_000,
                0,
                "gpt-5.4",
            ),
            (
                "december",
                "/missing/december.jsonl",
                _epoch("2026-12-03T10:00:00+00:00"),
                _epoch("2026-12-03T11:00:00+00:00"),
                "openai",
                None,
                100_000_000,
                0,
                "gpt-5.4",
            ),
        ],
    )
    con.commit()
    con.close()

    store = SQLiteStore(tmp_path / "agentscope.db")
    scan_all(store, ctx=DiscoveryContext(home=home), agent_ids={"codex"})
    store.ingest_events(
        [
            UsageEvent(
                id="antigravity-session",
                agentId="antigravity",
                sessionId="ag_metadata-only",
                timestamp="2026-11-20T10:00:00+00:00",
                eventType="session_start",
                status="metadata_only",
                sourceRecordId="antigravity:session",
                metadata={"stepCount": 12},
            )
        ]
    )

    november = get_overview(store, date_from="2026-11-01", date_to="2026-11-30")
    assert november["totals"]["sessions"] == 3
    assert november["totals"]["totalTokens"] == 1_350_000_000
    assert november["totals"]["summaryOnlyTokens"] == 1_350_000_000
    assert november["totals"]["summaryOnlySessions"] == 2
    assert november["totals"]["sessionsWithoutTokenBreakdown"] == 3
    assert november["totals"]["inputTokens"] is None
    assert november["totals"]["outputTokens"] is None

    comparisons = get_agents_comparison(store, date_from="2026-11-01", date_to="2026-11-30")
    by_agent = {agent["agentId"]: agent for agent in comparisons["agents"]}
    assert by_agent["codex"]["sessions"] == 2
    assert by_agent["codex"]["totalTokens"] == 1_350_000_000
    assert by_agent["codex"]["summaryOnlyTokens"] == 1_350_000_000
    assert by_agent["antigravity"]["sessions"] == 1
    assert by_agent["antigravity"]["totalTokens"] is None

    calendar = get_activity_calendar(store, date_from="2026-11-01", date_to="2026-11-30")
    assert sum(day["tokens"] for day in calendar["days"]) == 1_350_000_000
    assert sum(day["summaryOnlyTokens"] for day in calendar["days"]) == 1_350_000_000
    drilldown = get_day_drilldown(store, "2026-11-05")
    assert drilldown["summary"]["tokens"] == 1_100_000_000
    assert drilldown["summary"]["summaryOnlyTokens"] == 1_100_000_000

    december = get_overview(store, date_from="2026-12-01", date_to="2026-12-31")
    assert december["totals"]["totalTokens"] == 100_000_000

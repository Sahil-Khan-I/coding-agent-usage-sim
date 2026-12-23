"""Regression tests for AgentScope scanner, model identification, pricing, backfill, and reconciliation."""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from scanner.adapters.base import DiscoveryContext
from scanner.adapters.codex import CodexAdapter
from scanner.adapters.registry import backfill_history, scan_all
from scanner.analysis.diagnostics import audit_pricing_coverage, run_integrity_audit
from scanner.analysis.queries import get_overview, list_sessions
from scanner.analysis.reconciliation import reconcile_agents
from scanner.analysis.reports import ReportConfig, build_report_data, render_markdown
from scanner.model_identity import resolve_model_identity
from scanner.pricing import PricingRegistry
from scanner.schemas import UsageEvent
from scanner.storage.sqlite_store import SQLiteStore
from tests.fixtures import isolate_agent_path_overrides


def test_manual_pricing_calculation_fixture_decimal_exact() -> None:
    reg = PricingRegistry({
        "version": "fixture-1",
        "models": [
            {
                "id": "fixture-model",
                "provider": "anthropic",
                "inputPer1M": 3.0,
                "cachedInputPer1M": 0.30,
                "cacheReadPer1M": 0.30,
                "cacheWritePer1M": 3.75,
                "outputPer1M": 15.0,
                "reasoningIncludedInOutput": True,
                "effectiveDate": "2026-01-01",
                "historicalRates": [
                    {
                        "effectiveFrom": "2025-01-01",
                        "effectiveTo": "2025-12-31",
                        "inputPer1M": 6.0,
                        "outputPer1M": 30.0,
                        "cacheReadPer1M": 0.60,
                        "cacheWritePer1M": 7.50,
                    }
                ],
            },
            {
                "id": "fixture-separate-reasoning",
                "provider": "openai",
                "inputPer1M": 2.0,
                "outputPer1M": 10.0,
                "cacheReadPer1M": 0.10,
                "reasoningIncludedInOutput": False,
                "effectiveDate": "2026-01-01",
            },
        ],
    })
    # Cache-inclusive input: 1,000,000 total input with 750,000 cached -> 250,000 uncached
    total_input = 1_000_000
    cached = 750_000
    uncached = total_input - cached
    calc = reg.calculate("fixture-model", input_tokens=uncached, cache_read_tokens=cached, output_tokens=100_000, event_timestamp="2026-06-01T00:00:00Z")
    assert calc.unrounded_usd == Decimal("2.475")
    assert calc.pricing_confidence == "exact"

    # Historical rate
    hist = reg.calculate("fixture-model", input_tokens=1_000_000, output_tokens=0, event_timestamp="2025-06-01T00:00:00Z")
    assert hist.unrounded_usd == Decimal("6.000000")
    assert hist.pricing_confidence == "historical"

    # Separate reasoning tokens
    sep = reg.calculate("fixture-separate-reasoning", input_tokens=1_000_000, output_tokens=100_000, reasoning_tokens=50_000)
    assert sep.unrounded_usd == Decimal("3.5")

    # Unknown model stays None
    unk = reg.calculate("nonexistent-model-xyz", input_tokens=1000, output_tokens=500)
    assert unk.estimated_usd is None
    assert unk.pricing_confidence == "unavailable"


def test_model_identity_preserves_ambiguity_and_overrides() -> None:
    amb = resolve_model_identity("default", source_evidence="cursor.conversation_summaries")
    assert amb.resolution_method == "AMBIGUOUS"
    assert amb.pricing_eligibility == "unresolved_model"

    ov = resolve_model_identity(
        "custom-alias-x",
        overrides={"custom-alias-x": {"target_model_id": "gpt-6.2-sol", "provider": "openai"}},
        source_evidence="user_override",
    )
    assert ov.resolution_method == "VERIFIED_ALIAS"
    assert ov.normalized_model == "gpt-6.2-sol"
    assert ov.pricing_eligibility == "eligible"


def test_codex_archived_and_sqlite_missing_rollout_and_backfill(tmp_path: Path, monkeypatch) -> None:
    isolate_agent_path_overrides(monkeypatch)
    home = tmp_path / "home"
    codex_dir = home / ".codex"
    (codex_dir / "sessions" / "2026" / "12" / "20").mkdir(parents=True)
    (codex_dir / "archived_sessions" / "2026" / "10" / "01").mkdir(parents=True)

    # Active session JSONL with cumulative counters
    active_f = codex_dir / "sessions" / "2026" / "12" / "20" / "rollout-active.jsonl"
    active_f.write_text(
        "\n".join([
            json.dumps({"timestamp": "2026-12-20T10:00:00Z", "type": "session_meta", "payload": {"cwd": "/tmp/proj1"}}),
            json.dumps({"timestamp": "2026-12-20T10:00:01Z", "type": "turn_context", "payload": {"model": "gpt-6.2-sol", "cwd": "/tmp/proj1"}}),
            json.dumps({"timestamp": "2026-12-20T10:00:02Z", "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1000, "cached_input_tokens": 200, "output_tokens": 100}}}}),
            json.dumps({"timestamp": "2026-12-20T10:00:03Z", "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 1500, "cached_input_tokens": 500, "output_tokens": 150}}}}),
        ]) + "\n",
        encoding="utf-8",
    )

    # SQLite state_5.sqlite with an older thread whose rollout JSONL is missing on disk
    dbp = codex_dir / "state_5.sqlite"
    con = sqlite3.connect(dbp)
    con.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, created_at INTEGER, updated_at INTEGER, model_provider TEXT, cwd TEXT, tokens_used INTEGER, archived INTEGER, model TEXT)")
    con.execute("INSERT INTO threads VALUES ('th_old', '/tmp/rollout-old-missing.jsonl', 1788677177, 1788688726, 'openai', '/tmp/proj1', 50000, 1, 'gpt-5.6-sol')")
    con.commit()
    con.close()

    store = SQLiteStore(tmp_path / "agentscope.db")
    ctx = DiscoveryContext(home=home)
    prog1 = scan_all(store, ctx=ctx, agent_ids={"codex"})
    assert prog1.sessions_imported == 2

    # Now add an archived session with an older timestamp AFTER incremental scan
    arch_f = codex_dir / "archived_sessions" / "2026" / "10" / "01" / "rollout-archived.jsonl"
    arch_f.write_text(
        "\n".join([
            json.dumps({"timestamp": "2026-10-01T10:00:00Z", "type": "session_meta", "payload": {"cwd": "/tmp/proj1"}}),
            json.dumps({"timestamp": "2026-10-01T10:00:01Z", "type": "turn_context", "payload": {"model": "gpt-6.3-astra"}}),
            json.dumps({"timestamp": "2026-10-01T10:00:02Z", "type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {"input_tokens": 2000, "cached_input_tokens": 0, "output_tokens": 100}}}}),
        ]) + "\n",
        encoding="utf-8",
    )

    bf = backfill_history(store, ctx=ctx, agent_ids={"codex"}, reprice=True)
    assert bf["status"] == "completed"
    assert bf["inserted"] > 0

    # Idempotent repeat scan
    bf2 = backfill_history(store, ctx=ctx, agent_ids={"codex"}, reprice=True)
    assert bf2["inserted"] == 0

    sess = list_sessions(store, agent_id="codex", limit=50)
    assert sess["total"] == 3

    integrity = run_integrity_audit(store)
    assert integrity["healthy"] is True
    assert integrity["duplicateSourceRecords"] == 0

    ov = get_overview(store)
    rpt = build_report_data(store, ReportConfig(period="lifetime"))
    assert abs((ov["totals"]["estimatedUsd"] or 0) - (rpt["overview"]["totals"]["estimatedUsd"] or 0)) < 1e-4
    md = render_markdown(rpt)
    assert "Historical Reconciliation & Pricing Coverage" in md


def test_codex_parent_link_rescan_is_safe_and_idempotent(tmp_path: Path, monkeypatch) -> None:
    isolate_agent_path_overrides(monkeypatch)
    home = tmp_path / "home"
    codex_root = home / ".codex"
    sessions = codex_root / "sessions"
    sessions.mkdir(parents=True)

    rollouts = {
        "parent-a": sessions / "parent-a.jsonl",
        "parent-b": sessions / "parent-b.jsonl",
        "child": sessions / "child.jsonl",
        "orphan": sessions / "orphan.jsonl",
        "missing-parent": sessions / "missing-parent.jsonl",
        "sqlite-child": sessions / "sqlite-child.jsonl",
        "ambiguous": sessions / "ambiguous.jsonl",
        "existing-link": sessions / "existing-link.jsonl",
    }
    for path in rollouts.values():
        path.write_text(
            "\n".join([
                json.dumps({
                    "type": "session_meta",
                    "timestamp": "2026-12-20T10:00:00Z",
                    "payload": {"cwd": "/synthetic/project"},
                }),
                json.dumps({
                    "type": "event_msg",
                    "timestamp": "2026-12-20T10:00:01Z",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "total_token_usage": {
                                "input_tokens": 100,
                                "cached_input_tokens": 0,
                                "output_tokens": 10,
                            },
                        },
                    },
                }),
            ]) + "\n",
            encoding="utf-8",
        )

    adapter = CodexAdapter()
    installation = adapter.discover(DiscoveryContext(home=home))[0]
    store = SQLiteStore(tmp_path / "codex-parent.sqlite")
    ctx = DiscoveryContext(home=home)
    original_events = adapter.scan(installation).events
    assert all(event.parent_session_id is None for event in original_events)
    scan_all(store, ctx=ctx, agent_ids={"codex"})
    store.ingest_events([UsageEvent(
        id="synthetic-copilot-event",
        agentId="copilot",
        sessionId="copilot-unaffected",
        timestamp="2026-12-20T10:00:00Z",
        eventType="session_start",
        sourceRecordId="synthetic-copilot-event",
    )])

    with store.connect() as db:
        db.execute("""
            UPDATE sessions
            SET parent_session_id = 'codex-preexisting-parent'
            WHERE session_id = 'codex_existing-link'
        """)
        assert db.execute(
            """
            SELECT COUNT(*) AS count FROM events
            WHERE agent_id = 'codex' AND session_id = 'codex_existing-link'
              AND parent_session_id IS NOT NULL
            """
        ).fetchone()["count"] == 0
        store._recompute_sessions(db, {"codex_existing-link"})
        preserved = db.execute(
            "SELECT parent_session_id FROM sessions WHERE session_id = 'codex_existing-link'"
        ).fetchone()["parent_session_id"]
    assert preserved == "codex-preexisting-parent"

    state_db = codex_root / "state_5.sqlite"
    con = sqlite3.connect(state_db)
    con.executescript(
        """
        CREATE TABLE threads (
            id TEXT PRIMARY KEY,
            rollout_path TEXT,
            created_at TEXT,
            updated_at TEXT,
            model_provider TEXT,
            cwd TEXT,
            model TEXT
        );
        CREATE TABLE thread_spawn_edges (
            parent_thread_id TEXT,
            child_thread_id TEXT
        );
        """
    )
    thread_ids = {
        "parent-a": "parent-thread-a",
        "parent-b": "parent-thread-b",
        "child": "child-thread",
        "orphan": "orphan-thread",
        "missing-parent": "missing-parent-thread",
        "sqlite-child": "sqlite-child-thread",
        "ambiguous": "ambiguous-thread",
        "existing-link": "existing-link-thread",
    }
    con.executemany(
        "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (
                thread_ids[name],
                str(path),
                "2026-12-20T10:00:00Z",
                None,
                "openai",
                "/synthetic/project",
                "gpt-5.4",
            )
            for name, path in rollouts.items()
        ],
    )
    con.execute(
        "INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            "sqlite-parent-thread",
            None,
            "2026-12-20T10:00:00Z",
            None,
            "openai",
            "/synthetic/project",
            "gpt-5.4",
        ),
    )
    con.executemany(
        "INSERT INTO thread_spawn_edges VALUES (?, ?)",
        [
            (thread_ids["parent-a"], thread_ids["child"]),
            (thread_ids["parent-a"], thread_ids["existing-link"]),
            (thread_ids["parent-a"], thread_ids["ambiguous"]),
            (thread_ids["parent-b"], thread_ids["ambiguous"]),
            ("missing-parent-thread-id", thread_ids["missing-parent"]),
            ("sqlite-parent-thread", thread_ids["sqlite-child"]),
        ],
    )
    con.commit()
    con.close()

    rescanned_events = adapter.scan(installation).events
    by_session = {}
    for event in rescanned_events:
        by_session.setdefault(event.session_id, set()).add(event.parent_session_id)
    assert by_session["codex_child"] == {"codex_parent-a"}
    assert by_session["codex_orphan"] == {None}
    assert by_session["codex_missing-parent"] == {None}
    assert by_session["codex_sqlite-child"] == {"codex_sqlite-parent-thread"}
    assert by_session["codex_ambiguous"] == {None}

    incremental = scan_all(store, ctx=ctx, agent_ids={"codex"})
    assert incremental.mode == "incremental"
    with store.connect() as db:
        assert db.execute(
            """
            SELECT COUNT(*) AS count FROM events
            WHERE agent_id = 'codex' AND session_id = 'codex_child'
              AND parent_session_id IS NOT NULL
            """
        ).fetchone()["count"] == 0
        assert db.execute(
            "SELECT 1 FROM sessions WHERE session_id = 'codex_sqlite-parent-thread'"
        ).fetchone()

    before_totals = get_overview(store)["totals"]

    def fail_session_recompute(*_args):
        raise RuntimeError("synthetic transaction failure")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_recompute_sessions", fail_session_recompute)
        with pytest.raises(RuntimeError, match="synthetic transaction failure"):
            store.ingest_events(rescanned_events)

    with store.connect() as db:
        rolled_back_parent = db.execute(
            "SELECT parent_session_id FROM sessions WHERE session_id = 'codex_child'"
        ).fetchone()["parent_session_id"]
        rolled_back_event_parents = db.execute(
            """
            SELECT DISTINCT parent_session_id FROM events
            WHERE agent_id = 'codex' AND session_id = 'codex_child'
            """
        ).fetchall()
    assert rolled_back_parent is None
    assert {row["parent_session_id"] for row in rolled_back_event_parents} == {None}

    repaired = backfill_history(store, ctx=ctx, agent_ids={"codex"}, reprice=False)
    assert repaired["status"] == "completed"
    assert repaired["inserted"] == 0

    repeated = backfill_history(store, ctx=ctx, agent_ids={"codex"}, reprice=False)
    assert repeated["status"] == "completed"
    assert repeated["inserted"] == 0

    with store.connect() as db:
        parent_by_session = {
            row["session_id"]: row["parent_session_id"]
            for row in db.execute("SELECT session_id, parent_session_id FROM sessions")
        }
        totals = get_overview(store)["totals"]
    assert parent_by_session["codex_child"] == "codex_parent-a"
    assert parent_by_session["codex_orphan"] is None
    assert parent_by_session["codex_missing-parent"] is None
    assert parent_by_session["codex_sqlite-child"] == "codex_sqlite-parent-thread"
    assert parent_by_session["codex_sqlite-parent-thread"] is None
    assert parent_by_session["codex_ambiguous"] is None
    assert parent_by_session["codex_existing-link"] == "codex-preexisting-parent"
    assert parent_by_session["copilot-unaffected"] is None
    assert totals == before_totals
    with store.connect() as db:
        assert db.execute(
            """
            SELECT COUNT(*) AS count FROM events
            WHERE agent_id = 'codex' AND session_id = 'codex_existing-link'
              AND parent_session_id IS NOT NULL
            """
        ).fetchone()["count"] == 0


def test_codex_parent_repair_scans_large_session_once(tmp_path: Path, monkeypatch) -> None:
    event_count = 512
    store = SQLiteStore(tmp_path / "large-codex-session.sqlite")
    original_events = [
        UsageEvent(
            id=f"large-codex-event-{index}",
            agentId="codex",
            sessionId="codex-large-session",
            timestamp="2026-12-20T10:00:00Z",
            eventType="session_start",
            sourceRecordId=f"large-codex-record-{index}",
        )
        for index in range(event_count)
    ]
    assert store.ingest_events(original_events)["inserted"] == event_count
    rescanned_events = [
        event.model_copy(update={"parent_session_id": "codex-large-parent"})
        for event in original_events
    ]

    query_plans = []
    with store.connect() as db:
        query_plans = db.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT 1
            FROM events INDEXED BY idx_events_session
            WHERE agent_id = 'codex'
              AND session_id = ?
              AND parent_session_id IS NOT NULL
              AND parent_session_id != ?
            LIMIT 1
            """,
            ("codex-large-session", "codex-large-parent"),
        ).fetchall()
    assert any("idx_events_session" in row["detail"] for row in query_plans)

    traced_statements = []
    original_connect = store.connect

    def traced_connect():
        connection = original_connect()
        connection.set_trace_callback(traced_statements.append)
        return connection

    monkeypatch.setattr(store, "connect", traced_connect)
    result = store.ingest_events(rescanned_events)
    assert result["skipped"] == event_count
    assert result["sessions_touched"] == 1
    conflict_probes = [
        sql for sql in traced_statements
        if "FROM events" in sql
        and "parent_session_id IS NOT NULL" in sql
        and "LIMIT 1" in sql
    ]
    assert len(conflict_probes) == 1
    with store.connect() as db:
        assert db.execute(
            """
            SELECT COUNT(*) AS count FROM events
            WHERE session_id = 'codex-large-session'
              AND parent_session_id = 'codex-large-parent'
            """
        ).fetchone()["count"] == event_count


def test_codex_parent_repair_preflight_blocks_concurrent_conflict(tmp_path: Path, monkeypatch) -> None:
    store = SQLiteStore(tmp_path / "codex-parent-concurrency.sqlite")
    original_events = [
        UsageEvent(
            id=f"concurrent-event-{index}",
            agentId="codex",
            sessionId="codex-concurrent-session",
            timestamp="2026-12-20T10:00:00Z",
            eventType="session_start",
            sourceRecordId=f"concurrent-record-{index}",
        )
        for index in range(2)
    ]
    store.ingest_events(original_events)
    rescanned_events = [
        event.model_copy(update={"parent_session_id": "codex-intended-parent"})
        for event in original_events
    ]
    race_result = {"attempted": False, "blocked": False}
    original_connect = store.connect

    def connect_with_competing_writer():
        connection = original_connect()

        def race_before_parent_update(statement: str) -> None:
            if (
                race_result["attempted"]
                or not statement.lstrip().upper().startswith("UPDATE EVENTS")
                or "PARENT_SESSION_ID" not in statement.upper()
            ):
                return
            race_result["attempted"] = True
            competing = sqlite3.connect(store.db_path, timeout=0)
            try:
                competing.execute(
                    "UPDATE events SET parent_session_id = ? WHERE id = ?",
                    ("codex-racing-parent", "concurrent-event-1"),
                )
                competing.commit()
            except sqlite3.OperationalError as exc:
                race_result["blocked"] = "locked" in str(exc).lower()
            finally:
                competing.close()

        connection.set_trace_callback(race_before_parent_update)
        return connection

    monkeypatch.setattr(store, "connect", connect_with_competing_writer)
    repaired = store.ingest_events(rescanned_events)
    assert repaired["sessions_touched"] == 1
    assert race_result == {"attempted": True, "blocked": True}
    with store.connect() as db:
        parents = {
            row["parent_session_id"]
            for row in db.execute(
                """
                SELECT parent_session_id FROM events
                WHERE session_id = 'codex-concurrent-session'
                """
            )
        }
    assert parents == {"codex-intended-parent"}


def test_copilot_and_opencode_adapters(tmp_path: Path, monkeypatch) -> None:
    isolate_agent_path_overrides(monkeypatch)
    home = tmp_path / "home"
    cop_sess = home / ".copilot" / "session-state" / "sess-abc"
    cop_sess.mkdir(parents=True)
    (cop_sess / "events.jsonl").write_text(
        "\n".join([
            json.dumps({"type": "session.start", "timestamp": "2026-11-03T06:50:19Z", "data": {"sessionId": "sess-abc", "selectedModel": "auto", "context": {"cwd": "/tmp/app"}}}),
            json.dumps({"type": "session.usage_record", "id": "u1", "timestamp": "2026-11-03T06:50:49Z", "data": {"usage": {"model": "gpt-6-luna", "inputTokens": 1000, "outputTokens": 100, "cacheReadTokens": 200, "cacheWriteTokens": 700, "reasoningTokens": 50, "copilotUsage": {"tokenDetails": [{"tokenType": "input", "tokenCount": 100}, {"tokenType": "cache_read", "tokenCount": 200}, {"tokenType": "cache_write", "tokenCount": 700}, {"tokenType": "output", "tokenCount": 100}]}}}}),
        ]) + "\n",
        encoding="utf-8",
    )

    oc_dir = home / ".local" / "share" / "opencode"
    oc_dir.mkdir(parents=True)
    con = sqlite3.connect(oc_dir / "opencode.db")
    con.execute("CREATE TABLE session (id TEXT PRIMARY KEY, directory TEXT, time_created INTEGER, time_updated INTEGER, parent_id TEXT, model TEXT, version TEXT)")
    con.execute("CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT)")
    con.execute("INSERT INTO session VALUES ('s1', '/tmp/app', 1793872058552, 1793872088102, NULL, NULL, '1.19.5')")
    con.execute("INSERT INTO message VALUES ('m1', 's1', 1793872058562, 1793872088102, ?)", (json.dumps({"role": "assistant", "modelID": "qwen2.5-coder:14b", "providerID": "ollama", "tokens": {"input": 500, "output": 50, "reasoning": 0, "cache": {"read": 10, "write": 0}}}),))
    con.commit()
    con.close()

    store = SQLiteStore(tmp_path / "agentscope.db")
    ctx = DiscoveryContext(home=home)
    scan_all(store, ctx=ctx, agent_ids={"copilot", "opencode"})

    audit = audit_pricing_coverage(store)
    assert audit["summary"]["totalTokenizedRequests"] == 2
    assert audit["summary"]["pricedRequests"] == 2

    rec = reconcile_agents(store, ctx=ctx)
    by_id = {a["agentId"]: a for a in rec["agents"]}
    assert by_id["copilot"]["sessionsImported"] == 1
    assert by_id["opencode"]["sessionsImported"] == 1

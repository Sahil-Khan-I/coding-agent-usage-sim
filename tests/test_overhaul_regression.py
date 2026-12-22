"""Regression tests for AgentScope scanner, model identification, pricing, backfill, and reconciliation."""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from pathlib import Path

from scanner.adapters.base import DiscoveryContext
from scanner.adapters.codex import CodexAdapter
from scanner.adapters.copilot import CopilotAdapter
from scanner.adapters.opencode import OpenCodeAdapter
from scanner.adapters.registry import backfill_history, scan_all
from scanner.analysis.diagnostics import audit_pricing_coverage, run_integrity_audit
from scanner.analysis.queries import get_overview, list_sessions
from scanner.analysis.reconciliation import reconcile_agents
from scanner.analysis.reports import ReportConfig, build_report_data, render_markdown
from scanner.model_identity import resolve_model_identity
from scanner.pricing import PricingRegistry
from scanner.storage.sqlite_store import SQLiteStore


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


def test_codex_archived_and_sqlite_missing_rollout_and_backfill(tmp_path: Path) -> None:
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


def test_copilot_and_opencode_adapters(tmp_path: Path) -> None:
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

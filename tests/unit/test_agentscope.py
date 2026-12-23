"""Comprehensive unit, integration, and security tests for AgentScope."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scanner.adapters.base import DiscoveryContext
from scanner.adapters.claude_code import ClaudeCodeAdapter
from scanner.adapters.codex import CodexAdapter
from scanner.adapters.registry import scan_all
from scanner.analysis.queries import get_overview, get_session_timeline
from scanner.api.server import create_app
from scanner.cli.main import main as cli_main
from scanner.security.guards import validate_custom_directory
from scanner.storage.sqlite_store import SQLiteStore
from tests.fixtures import AGENT_PATH_OVERRIDE_ENV, isolate_agent_path_overrides


def _write_jsonl(path: Path, *records: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")


def test_claude_code_dedup_streaming_and_subagent(tmp_path: Path, monkeypatch) -> None:
    isolate_agent_path_overrides(monkeypatch)
    home = tmp_path
    ts = "2026-12-20T10:00:00+00:00"
    main_file = home / ".claude/projects/demo-app/sess-1.jsonl"
    sub_file = home / ".claude/projects/demo-app/sess-1/subagents/sub-1.jsonl"
    fork_file = home / ".claude/projects/demo-app/sess-1-fork.jsonl"

    user_rec = {
        "type": "user",
        "uuid": "u-1",
        "timestamp": ts,
        "cwd": "/Users/dev/demo-app",
        "message": {"role": "user", "content": "SECRET_PROMPT_SHOULD_NOT_BE_STORED"},
    }
    stream_chunk_1 = {
        "type": "assistant",
        "uuid": "a-1",
        "timestamp": ts,
        "message": {
            "id": "msg_1",
            "model": "claude-sonnet-4-6",
            "content": [{"type": "thinking", "thinking": "..."}],
            "usage": {"input_tokens": 100, "output_tokens": 10, "cache_read_input_tokens": 500, "cache_creation_input_tokens": 200},
        },
    }
    stream_chunk_2 = {
        "type": "assistant",
        "uuid": "a-2",
        "timestamp": ts,
        "message": {
            "id": "msg_1",
            "model": "claude-sonnet-4-6",
            "content": [{"type": "tool_use", "id": "tu_1", "name": "read_file", "input": {"file_path": "/a/b/main.py"}}],
            "usage": {"input_tokens": 100, "output_tokens": 60, "cache_read_input_tokens": 500, "cache_creation_input_tokens": 200},
        },
    }
    _write_jsonl(main_file, user_rec, stream_chunk_1, stream_chunk_2)
    # Forked session repeats u-1 & msg_1 — must deduplicate!
    _write_jsonl(fork_file, user_rec, stream_chunk_2)
    _write_jsonl(
        sub_file,
        {
            "type": "assistant",
            "uuid": "sub-a-1",
            "timestamp": ts,
            "isSidechain": True,
            "message": {
                "id": "msg_sub_1",
                "model": "claude-haiku-4-5",
                "content": [],
                "usage": {"input_tokens": 50, "output_tokens": 20, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
            },
        },
    )

    store = SQLiteStore(tmp_path / "db.sqlite")
    adapter = ClaudeCodeAdapter()
    ctx = DiscoveryContext(home=home)
    insts = adapter.discover(ctx)
    assert len(insts) == 1
    res = adapter.scan(insts[0])
    store.ingest_events(res.events)

    ov = get_overview(store)
    # msg_1 (100 in, 60 out, 500 cr, 200 cw) + msg_sub_1 (50 in, 20 out)
    assert ov["totals"]["inputTokens"] == 150
    assert ov["totals"]["outputTokens"] == 80
    assert ov["totals"]["cacheReadTokens"] == 500
    assert ov["totals"]["cacheWriteTokens"] == 200
    assert ov["totals"]["toolCalls"] == 1

    # Verify raw prompt is never stored by default
    raw_dump = (tmp_path / "db.sqlite").read_bytes()
    assert b"SECRET_PROMPT_SHOULD_NOT_BE_STORED" not in raw_dump

    # Verify subagent parent link
    tl = get_session_timeline(store, "cc_sess-1")
    assert tl is not None
    assert len(tl["childSessions"]) == 1


def test_codex_cumulative_deltas_incremental_and_corruption(tmp_path: Path, monkeypatch) -> None:
    isolate_agent_path_overrides(monkeypatch)
    home = tmp_path
    sess = home / ".codex/sessions/2026/12/rollout-1.jsonl"
    _write_jsonl(
        sess,
        {"type": "session_meta", "timestamp": "2026-12-20T08:00:00Z", "payload": {"originator": "cli", "cwd": "/work/repo-a"}},
        {"type": "turn_context", "timestamp": "2026-12-20T08:00:01Z", "payload": {"cwd": "/work/repo-a", "model": "gpt-5.4", "effort": "high"}},
        {
            "type": "event_msg",
            "timestamp": "2026-12-20T08:00:05Z",
            "payload": {
                "type": "token_count",
                "info": {
                    "last_token_usage": {"input_tokens": 1200},
                    "total_token_usage": {"input_tokens": 1200, "output_tokens": 150, "cached_input_tokens": 800, "reasoning_output_tokens": 40},
                },
            },
        },
    )
    # Append a corrupted line + partial write without newline
    with sess.open("a", encoding="utf-8") as f:
        f.write("{broken json\n")
        f.write('{"partial": ')

    store = SQLiteStore(tmp_path / "codex.sqlite")
    adapter = CodexAdapter()
    inst = adapter.discover(DiscoveryContext(home=home))[0]

    res1 = adapter.scan(inst)
    assert res1.corrupted_records == 1
    store.ingest_events(res1.events)
    assert res1.checkpoint is not None
    store.save_checkpoint(res1.checkpoint)

    ov1 = get_overview(store)
    # uncached = 1200 - 800 = 400; cacheRead = 800; output = 150; reasoning = 40
    assert ov1["totals"]["inputTokens"] == 400
    assert ov1["totals"]["cacheReadTokens"] == 800
    assert ov1["totals"]["outputTokens"] == 150
    assert ov1["totals"]["reasoningTokens"] == 40

    # Complete the partial line and append a second cumulative token_count event
    with sess.open("a", encoding="utf-8") as f:
        f.write('true}\n')
        f.write(
            json.dumps({
                "type": "event_msg",
                "timestamp": "2026-12-20T08:01:00Z",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {"input_tokens": 1300},
                        "total_token_usage": {"input_tokens": 2500, "output_tokens": 300, "cached_input_tokens": 1800, "reasoning_output_tokens": 90},
                    },
                },
            })
            + "\n"
        )

    res2 = adapter.scan(inst, checkpoint=store.get_checkpoint("codex"))
    store.ingest_events(res2.events)
    ov2 = get_overview(store)
    # Cumulative totals must equal exact final total_token_usage: uncached = 2500 - 1800 = 700, cr = 1800, out = 300
    assert ov2["totals"]["inputTokens"] == 700
    assert ov2["totals"]["cacheReadTokens"] == 1800
    assert ov2["totals"]["outputTokens"] == 300


def test_gemini_reasoning_billing_and_cursor_null_semantics(tmp_path: Path, monkeypatch) -> None:
    isolate_agent_path_overrides(monkeypatch)
    home = tmp_path
    chat = home / ".gemini/tmp/proj1/chats/c1.json"
    chat.parent.mkdir(parents=True, exist_ok=True)
    chat.write_text(
        json.dumps({
            "projectHash": "abcdef1234567890",
            "messages": [
                {"type": "user", "timestamp": "2026-12-20T12:00:00Z", "content": "hi"},
                {
                    "type": "gemini",
                    "timestamp": "2026-12-20T12:00:02Z",
                    "model": "gemini-2.5-pro",
                    "tokens": {"input": 1000, "output": 200, "cached": 400, "thoughts": 100},
                    "toolCalls": [{"name": "bash"}],
                },
            ],
        }),
        encoding="utf-8",
    )

    db_path = home / ".cursor/ai-tracking/ai-code-tracking.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    with con:
        con.execute("CREATE TABLE conversation_summaries(updatedAt TEXT, model TEXT)")
        con.execute("INSERT INTO conversation_summaries VALUES('2026-12-20T12:00:00Z', 'gpt-5')")
    con.close()

    store = SQLiteStore(tmp_path / "mix.sqlite")
    scan_all(store, ctx=DiscoveryContext(home=home))

    ov = get_overview(store)
    by_agent = {a["agentId"]: a for a in ov["agents"]}
    assert by_agent["gemini_cli"]["inputTokens"] == 600
    assert by_agent["gemini_cli"]["cacheReadTokens"] == 400
    # Cursor must report null for unavailable tokens and estimatedUsd — never 0
    assert by_agent["cursor"]["inputTokens"] is None
    assert by_agent["cursor"]["estimatedUsd"] is None


def test_security_guards_and_fastapi_endpoints(tmp_path: Path, monkeypatch) -> None:
    isolate_agent_path_overrides(monkeypatch)
    home = tmp_path / "home"
    home.mkdir()
    ssh_dir = home / ".ssh"
    ssh_dir.mkdir()

    with pytest.raises(ValueError):
        validate_custom_directory(str(home), home=home)
    with pytest.raises(ValueError):
        validate_custom_directory(str(ssh_dir), home=home)

    # Create Gemini fixture inside home
    chat = home / ".gemini/tmp/p1/chats/c1.json"
    chat.parent.mkdir(parents=True, exist_ok=True)
    chat.write_text(
        json.dumps({
            "projectHash": "projhash123456",
            "messages": [
                {
                    "type": "gemini",
                    "timestamp": "2026-12-20T12:00:00Z",
                    "model": "gemini-2.5-pro",
                    "tokens": {"input": 50000, "output": 2000, "cached": 10000, "thoughts": 500},
                }
            ],
        }),
        encoding="utf-8",
    )

    app = create_app(data_dir=tmp_path / "data", home_dir=home, enable_watcher=False)
    client = TestClient(app)

    # Untrusted Host / Origin blocked
    bad_host = client.get("/api/health", headers={"Host": "evil.example.com"})
    assert bad_host.status_code == 403
    bad_origin = client.post("/api/scan", headers={"Origin": "https://evil.example.com"})
    assert bad_origin.status_code == 403

    assert client.get("/api/health").status_code == 200
    disc = client.get("/api/discover").json()
    assert len(disc["discovered"]) >= 1

    scan_res = client.post("/api/scan", json={"consentGranted": True})
    assert scan_res.status_code == 200
    assert scan_res.json()["status"] == "completed"

    ov = client.get("/api/overview").json()
    assert ov["totals"]["inputTokens"] == 40000

    sim = client.post("/api/simulate", json={"simpleShare": 0.6, "localShare": 0.2}).json()
    assert sim["policyResult"]["simulatedTotalUsd"] < sim["observedVolume"]["baselineEstimatedUsd"]

    # Research CSV/JSON/Parquet export
    csv_r = client.get("/api/export?format=csv")
    assert csv_r.status_code == 200
    assert "agent_id" in csv_r.text

    pq_r = client.get("/api/export?format=parquet")
    assert pq_r.status_code == 200
    assert pq_r.content[:4] == b"PAR1"

    # Demo seeding stays strictly separate from observed usage
    assert client.post("/api/demo/seed").status_code == 200
    ov_obs = client.get("/api/overview").json()
    ov_with_sim = client.get("/api/overview?includeSimulated=true").json()
    assert ov_obs["totals"]["sessions"] < ov_with_sim["totals"]["sessions"]

    # Insights, context, compatibility matrix
    assert client.get("/api/insights?includeSimulated=true").status_code == 200
    assert client.get("/api/context?includeSimulated=true").status_code == 200
    matrix = client.get("/api/compatibility").json()["matrix"]
    assert len(matrix) >= 20


def test_sqlite_wal_and_cli_roundtrip(tmp_path: Path, capsys) -> None:
    data_dir = tmp_path / "cli-data"
    store = SQLiteStore(data_dir / "agentscope.db")
    with store.connect() as con:
        mode = con.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal"
    assert store.get_schema_version() == 3

    rc = cli_main(["--data-dir", str(data_dir), "--json", "status"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["schemaVersion"] == 3


def test_diagnostics_and_backfill_use_configured_home(tmp_path: Path, monkeypatch) -> None:
    isolate_agent_path_overrides(monkeypatch)

    configured_home = tmp_path / "configured-home"
    decoy_home = tmp_path / "decoy-home"
    for home, filename, input_tokens in (
        (configured_home, "configured.json", 1200),
        (decoy_home, "decoy-one.json", 99999),
        (decoy_home, "decoy-two.json", 88888),
    ):
        chat = home / ".gemini" / "tmp" / "project" / "chats" / filename
        chat.parent.mkdir(parents=True, exist_ok=True)
        chat.write_text(
            json.dumps({
                "messages": [{
                    "type": "gemini",
                    "timestamp": "2026-12-20T12:00:00Z",
                    "model": "gemini-2.5-pro",
                    "tokens": {"input": input_tokens, "output": 75, "cached": 200, "thoughts": 0},
                }],
            }),
            encoding="utf-8",
        )

    monkeypatch.setenv("HOME", str(decoy_home))
    app = create_app(data_dir=tmp_path / "data", home_dir=configured_home, enable_watcher=False)
    client = TestClient(app)

    data_quality = client.get("/api/data-quality")
    assert data_quality.status_code == 200
    quality_agent = next(
        agent for agent in data_quality.json()["reconciliation"]["agents"] if agent["agentId"] == "gemini_cli"
    )
    assert quality_agent["sourceSessionsDiscovered"] == 1

    reconciliation = client.get("/api/diagnostics/reconciliation")
    assert reconciliation.status_code == 200
    recon_agent = next(
        agent for agent in reconciliation.json()["agents"] if agent["agentId"] == "gemini_cli"
    )
    assert recon_agent["sourceSessionsDiscovered"] == 1

    backfill = client.post(
        "/api/backfill",
        json={"agentIds": ["gemini_cli"], "reprice": False},
    )
    assert backfill.status_code == 200
    assert backfill.json()["filesExamined"] == 1
    overview = client.get("/api/overview")
    assert overview.status_code == 200
    assert overview.json()["totals"]["inputTokens"] == 1000

    decoy_app = create_app(data_dir=tmp_path / "decoy-data", home_dir=decoy_home, enable_watcher=False)
    decoy_client = TestClient(decoy_app)
    decoy_quality = decoy_client.get("/api/data-quality")
    assert decoy_quality.status_code == 200
    decoy_quality_agent = next(
        agent for agent in decoy_quality.json()["reconciliation"]["agents"] if agent["agentId"] == "gemini_cli"
    )
    assert decoy_quality_agent["sourceSessionsDiscovered"] == 2

    decoy_reconciliation = decoy_client.get("/api/diagnostics/reconciliation")
    assert decoy_reconciliation.status_code == 200
    decoy_recon_agent = next(
        agent for agent in decoy_reconciliation.json()["agents"] if agent["agentId"] == "gemini_cli"
    )
    assert decoy_recon_agent["sourceSessionsDiscovered"] == 2


def test_isolate_agent_path_overrides_clears_fake_values(tmp_path: Path, monkeypatch) -> None:
    fake_path = str(tmp_path / "fake-agent-data")
    for name in AGENT_PATH_OVERRIDE_ENV:
        monkeypatch.setenv(name, fake_path)

    isolate_agent_path_overrides(monkeypatch)

    assert all(name not in os.environ for name in AGENT_PATH_OVERRIDE_ENV)

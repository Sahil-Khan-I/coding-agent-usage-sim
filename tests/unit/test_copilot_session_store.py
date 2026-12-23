import json
import sqlite3
from pathlib import Path

from scanner.adapters.base import DiscoveryContext
from scanner.adapters.copilot import CopilotAdapter
from scanner.storage.sqlite_store import SQLiteStore


def _create_usage_store(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.execute(
        """
        CREATE TABLE assistant_usage_events (
            id INTEGER PRIMARY KEY,
            event_id TEXT,
            session_id TEXT,
            created_at TEXT,
            model TEXT,
            input_tokens INTEGER,
            output_tokens INTEGER,
            cache_read_tokens INTEGER,
            cache_write_tokens INTEGER,
            reasoning_tokens INTEGER,
            total_nano_aiu INTEGER,
            request_multiplier REAL,
            duration_ms INTEGER
        )
        """
    )
    return con


def _insert_usage(
    con: sqlite3.Connection,
    event_id: str,
    timestamp: str,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    reasoning_tokens: int = 0,
) -> None:
    con.execute(
        """
        INSERT INTO assistant_usage_events(
            event_id, session_id, created_at, model, input_tokens, output_tokens,
            cache_read_tokens, cache_write_tokens, reasoning_tokens,
            total_nano_aiu, request_multiplier, duration_ms
        ) VALUES (?, 'sess-abc', ?, 'gpt-6-luna', ?, ?, ?, ?, ?, 2000, 1.0, 500)
        """,
        (
            event_id,
            timestamp,
            input_tokens,
            output_tokens,
            cache_read_tokens,
            cache_write_tokens,
            reasoning_tokens,
        ),
    )


def test_copilot_session_store_imports_unique_usage_and_deduplicates_jsonl(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    copilot_dir = home / ".copilot"
    session_dir = copilot_dir / "session-state" / "sess-abc"
    session_dir.mkdir(parents=True)
    jsonl_path = session_dir / "events.jsonl"
    jsonl_path.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "type": "session.start",
                        "timestamp": "2026-11-03T06:50:19Z",
                        "data": {"sessionId": "sess-abc", "selectedModel": "gpt-6-luna"},
                    }
                ),
                json.dumps(
                    {
                        "type": "session.usage_record",
                        "id": "jsonl-usage",
                        "timestamp": "2026-11-03T06:50:49Z",
                        "data": {
                            "usage": {
                                "model": "gpt-6-luna",
                                "duration": 500,
                                "inputTokens": 1000,
                                "outputTokens": 100,
                                "cacheReadTokens": 200,
                                "cacheWriteTokens": 700,
                                "reasoningTokens": 50,
                                "copilotUsage": {
                                    "tokenDetails": [
                                        {"tokenType": "input", "tokenCount": 100},
                                        {"tokenType": "cache_read", "tokenCount": 200},
                                        {"tokenType": "cache_write", "tokenCount": 700},
                                        {"tokenType": "output", "tokenCount": 100},
                                    ]
                                },
                            }
                        },
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    usage_db = _create_usage_store(copilot_dir / "session-store.db")
    _insert_usage(
        usage_db,
        "overlapping-usage",
        "2026-11-03T06:50:49Z",
        1000,
        100,
        cache_read_tokens=200,
        cache_write_tokens=700,
        reasoning_tokens=50,
    )
    _insert_usage(
        usage_db,
        "database-only-usage",
        "2026-11-03T06:51:49Z",
        500,
        25,
        cache_read_tokens=100,
        cache_write_tokens=100,
    )
    usage_db.commit()
    usage_db.close()

    adapter = CopilotAdapter()
    installation = adapter.discover(
        DiscoveryContext(home=home, env={"COPILOT_HOME": str(copilot_dir)})
    )[0]
    store = SQLiteStore(tmp_path / "agentscope.db")

    result = adapter.scan(installation)
    first_stats = store.ingest_events(result.events)
    with store.connect() as con:
        rows = con.execute(
            """
            SELECT input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
                   reasoning_tokens, source_schema_version, metadata_json
            FROM events
            WHERE agent_id = 'copilot' AND event_type = 'model_request'
            ORDER BY timestamp
            """
        ).fetchall()

    assert first_stats["inserted"] == 3
    assert len(rows) == 2
    assert [tuple(row[:5]) for row in rows] == [(100, 100, 200, 700, 50), (300, 25, 100, 100, 0)]
    jsonl_metadata = json.loads(rows[0]["metadata_json"])
    assert jsonl_metadata["copilotTotalNanoAiu"] == 2000
    assert jsonl_metadata["copilotUsageStoreProvenance"] == "copilot.assistant_usage_events"
    db_metadata = json.loads(rows[1]["metadata_json"])
    assert rows[1]["source_schema_version"] == "copilot-session-store-v1"
    assert db_metadata["copilotTotalNanoAiu"] == 2000

    usage_db = sqlite3.connect(copilot_dir / "session-store.db")
    _insert_usage(usage_db, "later-usage", "2026-11-03T06:52:49Z", 300, 10, 50, 50)
    usage_db.commit()
    usage_db.close()

    next_result = adapter.scan(installation, checkpoint=result.checkpoint)
    store.ingest_events(next_result.events)
    with store.connect() as con:
        request_count = con.execute(
            "SELECT COUNT(*) FROM events WHERE agent_id = 'copilot' AND event_type = 'model_request'"
        ).fetchone()[0]

    assert request_count == 3

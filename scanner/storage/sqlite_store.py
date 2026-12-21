"""SQLite WAL persistence, versioned migrations, incremental rollups, and DuckDB export."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Optional

from scanner.schemas import (
    AgentInstallation,
    ScanCheckpoint,
    ScanProgress,
    UsageEvent,
)

SCHEMA_VERSION = 1

MIGRATIONS: list[tuple[int, str]] = [
    (
        1,
        """
        PRAGMA journal_mode = WAL;
        PRAGMA synchronous = NORMAL;
        PRAGMA foreign_keys = ON;

        CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            applied_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS installations (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            name TEXT NOT NULL,
            root_path TEXT NOT NULL,
            data_paths_json TEXT NOT NULL,
            detected_version TEXT,
            platform TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1,
            capabilities_json TEXT NOT NULL DEFAULT '{}',
            metadata_json TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS checkpoints (
            agent_id TEXT PRIMARY KEY,
            checkpoint_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS projects (
            project_id TEXT PRIMARY KEY,
            label TEXT,
            alias TEXT,
            raw_path_hash TEXT,
            excluded INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            parent_session_id TEXT,
            project_id TEXT,
            started_at TEXT,
            ended_at TEXT,
            duration_ms INTEGER,
            mode TEXT,
            primary_model TEXT,
            measurement TEXT NOT NULL DEFAULT 'observed',
            event_count INTEGER NOT NULL DEFAULT 0,
            model_requests INTEGER NOT NULL DEFAULT 0,
            tool_calls INTEGER NOT NULL DEFAULT 0,
            errors INTEGER NOT NULL DEFAULT 0,
            retries INTEGER NOT NULL DEFAULT 0,
            input_tokens INTEGER,
            output_tokens INTEGER,
            cache_read_tokens INTEGER,
            cache_write_tokens INTEGER,
            reasoning_tokens INTEGER,
            actual_usd REAL,
            estimated_usd REAL,
            metadata_json TEXT NOT NULL DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            provider TEXT,
            model TEXT,
            session_id TEXT NOT NULL,
            parent_session_id TEXT,
            project_id TEXT,
            timestamp TEXT NOT NULL,
            day_local TEXT NOT NULL,
            duration_ms INTEGER,
            event_type TEXT NOT NULL,
            input_tokens INTEGER,
            output_tokens INTEGER,
            cache_read_tokens INTEGER,
            cache_write_tokens INTEGER,
            reasoning_tokens INTEGER,
            actual_usd REAL,
            estimated_usd REAL,
            pricing_version TEXT,
            status TEXT,
            source_record_id TEXT NOT NULL,
            source_schema_version TEXT,
            measurement TEXT NOT NULL,
            metadata_json TEXT NOT NULL DEFAULT '{}',
            UNIQUE(agent_id, source_record_id)
        );

        CREATE TABLE IF NOT EXISTS daily_rollups (
            day_local TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            project_id TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            measurement TEXT NOT NULL DEFAULT 'observed',
            event_count INTEGER NOT NULL DEFAULT 0,
            model_requests INTEGER NOT NULL DEFAULT 0,
            tool_calls INTEGER NOT NULL DEFAULT 0,
            errors INTEGER NOT NULL DEFAULT 0,
            retries INTEGER NOT NULL DEFAULT 0,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            cache_read_tokens INTEGER NOT NULL DEFAULT 0,
            cache_write_tokens INTEGER NOT NULL DEFAULT 0,
            reasoning_tokens INTEGER NOT NULL DEFAULT 0,
            actual_usd REAL NOT NULL DEFAULT 0.0,
            estimated_usd REAL NOT NULL DEFAULT 0.0,
            PRIMARY KEY (day_local, agent_id, project_id, model, measurement)
        );

        CREATE TABLE IF NOT EXISTS scan_runs (
            run_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            agents_discovered INTEGER NOT NULL DEFAULT 0,
            files_examined INTEGER NOT NULL DEFAULT 0,
            sessions_imported INTEGER NOT NULL DEFAULT 0,
            events_processed INTEGER NOT NULL DEFAULT 0,
            unsupported_records INTEGER NOT NULL DEFAULT 0,
            elapsed_ms INTEGER NOT NULL DEFAULT 0,
            error TEXT,
            started_at TEXT NOT NULL,
            finished_at TEXT
        );

        CREATE TABLE IF NOT EXISTS subscriptions (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            plan_name TEXT NOT NULL,
            monthly_usd REAL NOT NULL,
            billing_cycle TEXT NOT NULL DEFAULT 'monthly',
            notes TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS custom_prices (
            model_id TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            input_per_1m REAL NOT NULL,
            output_per_1m REAL NOT NULL,
            cache_read_per_1m REAL NOT NULL DEFAULT 0.0,
            cache_write_per_1m REAL NOT NULL DEFAULT 0.0,
            currency TEXT NOT NULL DEFAULT 'USD',
            effective_date TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'User custom price'
        );

        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_events_ts ON events(timestamp);
        CREATE INDEX IF NOT EXISTS idx_events_day ON events(day_local);
        CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id, timestamp);
        CREATE INDEX IF NOT EXISTS idx_events_agent_day ON events(agent_id, day_local);
        CREATE INDEX IF NOT EXISTS idx_events_project_day ON events(project_id, day_local);
        CREATE INDEX IF NOT EXISTS idx_events_model ON events(model);
        CREATE INDEX IF NOT EXISTS idx_events_meas ON events(measurement);
        CREATE INDEX IF NOT EXISTS idx_sessions_agent ON sessions(agent_id, started_at);
        CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project_id, started_at);
        CREATE INDEX IF NOT EXISTS idx_sessions_meas ON sessions(measurement, estimated_usd DESC, started_at DESC);
        """,
    ),
]


def _day_local_from_iso(ts_iso: str) -> str:
    try:
        s = ts_iso[:-1] + "+00:00" if ts_iso.endswith("Z") else ts_iso
        d = dt.datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone().date().isoformat()
    except ValueError:
        return ts_iso[:10]


class SQLiteStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=15.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA foreign_keys = ON")
        return con

    def _init_db(self) -> None:
        with self.connect() as con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {r[0] for r in con.execute("SELECT version FROM schema_migrations").fetchall()}
            now = dt.datetime.now(dt.timezone.utc).isoformat()
            for ver, sql in MIGRATIONS:
                if ver not in applied:
                    con.executescript(sql)
                    con.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)", (ver, now))

    def get_schema_version(self) -> int:
        with self.connect() as con:
            row = con.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
            return int(row["v"] or 0) if row else 0

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.connect() as con:
            row = con.execute("SELECT value_json FROM app_settings WHERE key = ?", (key,)).fetchone()
            if not row:
                return default
            return json.loads(row["value_json"])

    def set_setting(self, key: str, value: Any) -> None:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with self.connect() as con:
            con.execute(
                """
                INSERT INTO app_settings(key, value_json, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), now),
            )

    def upsert_installation(self, inst: AgentInstallation, capabilities: dict[str, Any]) -> None:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with self.connect() as con:
            existing = con.execute("SELECT enabled FROM installations WHERE id = ?", (inst.id,)).fetchone()
            enabled = int(existing["enabled"]) if existing is not None else int(inst.enabled)
            con.execute(
                """
                INSERT INTO installations(
                    id, agent_id, name, root_path, data_paths_json, detected_version,
                    platform, enabled, capabilities_json, metadata_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name = excluded.name,
                    root_path = excluded.root_path,
                    data_paths_json = excluded.data_paths_json,
                    detected_version = excluded.detected_version,
                    platform = excluded.platform,
                    capabilities_json = excluded.capabilities_json,
                    metadata_json = excluded.metadata_json,
                    updated_at = excluded.updated_at
                """,
                (
                    inst.id,
                    inst.agent_id,
                    inst.name,
                    inst.root_path,
                    json.dumps(inst.data_paths),
                    inst.detected_version,
                    inst.platform,
                    enabled,
                    json.dumps(capabilities),
                    json.dumps(inst.metadata),
                    now,
                ),
            )

    def list_installations(self) -> list[dict[str, Any]]:
        with self.connect() as con:
            rows = con.execute("SELECT * FROM installations ORDER BY name").fetchall()
            out = []
            for r in rows:
                out.append({
                    "id": r["id"],
                    "agentId": r["agent_id"],
                    "name": r["name"],
                    "rootPath": r["root_path"],
                    "dataPaths": json.loads(r["data_paths_json"]),
                    "detectedVersion": r["detected_version"],
                    "platform": r["platform"],
                    "enabled": bool(r["enabled"]),
                    "capabilities": json.loads(r["capabilities_json"]),
                    "metadata": json.loads(r["metadata_json"]),
                    "updatedAt": r["updated_at"],
                })
            return out

    def set_agent_enabled(self, agent_id: str, enabled: bool) -> None:
        with self.connect() as con:
            con.execute("UPDATE installations SET enabled = ? WHERE agent_id = ?", (int(enabled), agent_id))

    def get_checkpoint(self, agent_id: str) -> Optional[ScanCheckpoint]:
        with self.connect() as con:
            row = con.execute("SELECT checkpoint_json FROM checkpoints WHERE agent_id = ?", (agent_id,)).fetchone()
            if not row:
                return None
            return ScanCheckpoint.model_validate_json(row["checkpoint_json"])

    def save_checkpoint(self, cp: ScanCheckpoint) -> None:
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        with self.connect() as con:
            con.execute(
                """
                INSERT INTO checkpoints(agent_id, checkpoint_json, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(agent_id) DO UPDATE SET checkpoint_json = excluded.checkpoint_json, updated_at = excluded.updated_at
                """,
                (cp.agent_id, cp.model_dump_json(by_alias=True), now),
            )

    def ingest_events(self, events: Iterable[UsageEvent]) -> dict[str, int]:
        """Insert events idempotently (deduped by (agent_id, source_record_id)) and update sessions & rollups."""
        batch = list(events)
        if not batch:
            return {"inserted": 0, "skipped": 0, "sessions_touched": 0}

        now = dt.datetime.now(dt.timezone.utc).isoformat()
        inserted = 0
        skipped = 0
        touched_sessions: set[str] = set()
        seen_projects: dict[str, Optional[str]] = {}

        with self.connect() as con:
            for ev in batch:
                day_local = _day_local_from_iso(ev.timestamp)
                if ev.project_id:
                    seen_projects[ev.project_id] = ev.metadata.get("projectLabel") or ev.project_id

                cur = con.execute(
                    """
                    INSERT OR IGNORE INTO events(
                        id, agent_id, provider, model, session_id, parent_session_id, project_id,
                        timestamp, day_local, duration_ms, event_type,
                        input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
                        actual_usd, estimated_usd, pricing_version, status,
                        source_record_id, source_schema_version, measurement, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev.id,
                        ev.agent_id,
                        ev.provider,
                        ev.model,
                        ev.session_id,
                        ev.parent_session_id,
                        ev.project_id,
                        ev.timestamp,
                        day_local,
                        ev.duration_ms,
                        ev.event_type,
                        ev.tokens.input,
                        ev.tokens.output,
                        ev.tokens.cache_read,
                        ev.tokens.cache_write,
                        ev.tokens.reasoning,
                        ev.cost.actual_usd,
                        ev.cost.estimated_usd,
                        ev.cost.pricing_version,
                        ev.status,
                        ev.source_record_id,
                        ev.source_schema_version,
                        ev.measurement,
                        json.dumps(ev.metadata),
                    ),
                )
                if cur.rowcount == 0:
                    skipped += 1
                    continue
                inserted += 1
                touched_sessions.add(ev.session_id)

                is_req = 1 if ev.event_type == "model_request" else 0
                is_tool = 1 if ev.event_type in ("tool_call", "file_read", "file_write", "command") else 0
                is_err = 1 if ev.event_type == "error" or ev.status == "error" else 0
                is_retry = 1 if ev.event_type == "retry" else 0

                con.execute(
                    """
                    INSERT INTO daily_rollups(
                        day_local, agent_id, project_id, model, measurement,
                        event_count, model_requests, tool_calls, errors, retries,
                        input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
                        actual_usd, estimated_usd
                    ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(day_local, agent_id, project_id, model, measurement) DO UPDATE SET
                        event_count = event_count + 1,
                        model_requests = model_requests + excluded.model_requests,
                        tool_calls = tool_calls + excluded.tool_calls,
                        errors = errors + excluded.errors,
                        retries = retries + excluded.retries,
                        input_tokens = input_tokens + excluded.input_tokens,
                        output_tokens = output_tokens + excluded.output_tokens,
                        cache_read_tokens = cache_read_tokens + excluded.cache_read_tokens,
                        cache_write_tokens = cache_write_tokens + excluded.cache_write_tokens,
                        reasoning_tokens = reasoning_tokens + excluded.reasoning_tokens,
                        actual_usd = actual_usd + excluded.actual_usd,
                        estimated_usd = estimated_usd + excluded.estimated_usd
                    """,
                    (
                        day_local,
                        ev.agent_id,
                        ev.project_id or "",
                        ev.model or "",
                        ev.measurement,
                        is_req,
                        is_tool,
                        is_err,
                        is_retry,
                        ev.tokens.input or 0,
                        ev.tokens.output or 0,
                        ev.tokens.cache_read or 0,
                        ev.tokens.cache_write or 0,
                        ev.tokens.reasoning or 0,
                        ev.cost.actual_usd or 0.0,
                        ev.cost.estimated_usd or 0.0,
                    ),
                )

            for pid, label in seen_projects.items():
                con.execute(
                    """
                    INSERT INTO projects(project_id, label, updated_at) VALUES (?, ?, ?)
                    ON CONFLICT(project_id) DO UPDATE SET
                        label = COALESCE(projects.label, excluded.label),
                        updated_at = excluded.updated_at
                    """,
                    (pid, label, now),
                )

            self._recompute_sessions(con, touched_sessions)

        return {"inserted": inserted, "skipped": skipped, "sessions_touched": len(touched_sessions)}

    def _recompute_sessions(self, con: sqlite3.Connection, session_ids: set[str]) -> None:
        if not session_ids:
            return
        for sid in session_ids:
            row = con.execute(
                """
                SELECT
                    agent_id,
                    MAX(parent_session_id) AS parent_session_id,
                    MAX(project_id) AS project_id,
                    MIN(timestamp) AS started_at,
                    MAX(timestamp) AS ended_at,
                    MAX(measurement) AS measurement,
                    COUNT(*) AS event_count,
                    SUM(CASE WHEN event_type = 'model_request' THEN 1 ELSE 0 END) AS model_requests,
                    SUM(CASE WHEN event_type IN ('tool_call','file_read','file_write','command') THEN 1 ELSE 0 END) AS tool_calls,
                    SUM(CASE WHEN event_type = 'error' OR status = 'error' THEN 1 ELSE 0 END) AS errors,
                    SUM(CASE WHEN event_type = 'retry' THEN 1 ELSE 0 END) AS retries,
                    CASE WHEN COUNT(input_tokens) > 0 THEN SUM(COALESCE(input_tokens, 0)) ELSE NULL END AS input_tokens,
                    CASE WHEN COUNT(output_tokens) > 0 THEN SUM(COALESCE(output_tokens, 0)) ELSE NULL END AS output_tokens,
                    CASE WHEN COUNT(cache_read_tokens) > 0 THEN SUM(COALESCE(cache_read_tokens, 0)) ELSE NULL END AS cache_read_tokens,
                    CASE WHEN COUNT(cache_write_tokens) > 0 THEN SUM(COALESCE(cache_write_tokens, 0)) ELSE NULL END AS cache_write_tokens,
                    CASE WHEN COUNT(reasoning_tokens) > 0 THEN SUM(COALESCE(reasoning_tokens, 0)) ELSE NULL END AS reasoning_tokens,
                    CASE WHEN COUNT(actual_usd) > 0 THEN SUM(COALESCE(actual_usd, 0.0)) ELSE NULL END AS actual_usd,
                    CASE WHEN COUNT(estimated_usd) > 0 THEN SUM(COALESCE(estimated_usd, 0.0)) ELSE NULL END AS estimated_usd
                FROM events
                WHERE session_id = ?
                """,
                (sid,),
            ).fetchone()
            if not row or not row["agent_id"]:
                continue

            model_row = con.execute(
                """
                SELECT model, COUNT(*) AS c FROM events
                WHERE session_id = ? AND model IS NOT NULL AND model != ''
                GROUP BY model ORDER BY c DESC LIMIT 1
                """,
                (sid,),
            ).fetchone()
            primary_model = model_row["model"] if model_row else None

            duration_ms: Optional[int] = None
            if row["started_at"] and row["ended_at"]:
                try:
                    t0 = dt.datetime.fromisoformat(row["started_at"].replace("Z", "+00:00"))
                    t1 = dt.datetime.fromisoformat(row["ended_at"].replace("Z", "+00:00"))
                    diff = int((t1 - t0).total_seconds() * 1000)
                    if diff >= 0:
                        duration_ms = diff
                except ValueError:
                    pass

            con.execute(
                """
                INSERT INTO sessions(
                    session_id, agent_id, parent_session_id, project_id, started_at, ended_at,
                    duration_ms, primary_model, measurement, event_count, model_requests, tool_calls,
                    errors, retries, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens,
                    reasoning_tokens, actual_usd, estimated_usd
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    parent_session_id = excluded.parent_session_id,
                    project_id = excluded.project_id,
                    started_at = excluded.started_at,
                    ended_at = excluded.ended_at,
                    duration_ms = excluded.duration_ms,
                    primary_model = excluded.primary_model,
                    measurement = excluded.measurement,
                    event_count = excluded.event_count,
                    model_requests = excluded.model_requests,
                    tool_calls = excluded.tool_calls,
                    errors = excluded.errors,
                    retries = excluded.retries,
                    input_tokens = excluded.input_tokens,
                    output_tokens = excluded.output_tokens,
                    cache_read_tokens = excluded.cache_read_tokens,
                    cache_write_tokens = excluded.cache_write_tokens,
                    reasoning_tokens = excluded.reasoning_tokens,
                    actual_usd = excluded.actual_usd,
                    estimated_usd = excluded.estimated_usd
                """,
                (
                    sid,
                    row["agent_id"],
                    row["parent_session_id"],
                    row["project_id"],
                    row["started_at"],
                    row["ended_at"],
                    duration_ms,
                    primary_model,
                    row["measurement"],
                    row["event_count"],
                    row["model_requests"],
                    row["tool_calls"],
                    row["errors"],
                    row["retries"],
                    row["input_tokens"],
                    row["output_tokens"],
                    row["cache_read_tokens"],
                    row["cache_write_tokens"],
                    row["reasoning_tokens"],
                    row["actual_usd"],
                    row["estimated_usd"],
                ),
            )

    def record_scan_run(self, prog: ScanProgress, started_at: str, finished_at: Optional[str] = None) -> None:
        with self.connect() as con:
            con.execute(
                """
                INSERT INTO scan_runs(
                    run_id, status, agents_discovered, files_examined, sessions_imported,
                    events_processed, unsupported_records, elapsed_ms, error, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    agents_discovered = excluded.agents_discovered,
                    files_examined = excluded.files_examined,
                    sessions_imported = excluded.sessions_imported,
                    events_processed = excluded.events_processed,
                    unsupported_records = excluded.unsupported_records,
                    elapsed_ms = excluded.elapsed_ms,
                    error = excluded.error,
                    finished_at = excluded.finished_at
                """,
                (
                    prog.run_id,
                    prog.status,
                    prog.agents_discovered,
                    prog.files_examined,
                    prog.sessions_imported,
                    prog.events_processed,
                    prog.unsupported_records,
                    prog.elapsed_ms,
                    prog.error,
                    started_at,
                    finished_at,
                ),
            )

    def clear_all_data(self, keep_settings: bool = True) -> None:
        with self.connect() as con:
            for tbl in ("events", "sessions", "daily_rollups", "projects", "checkpoints", "installations", "scan_runs"):
                con.execute(f"DELETE FROM {tbl}")
            if not keep_settings:
                for tbl in ("subscriptions", "custom_prices", "app_settings"):
                    con.execute(f"DELETE FROM {tbl}")

    def delete_simulated_data(self) -> None:
        with self.connect() as con:
            con.execute("DELETE FROM events WHERE measurement = 'simulated'")
            con.execute("DELETE FROM sessions WHERE measurement = 'simulated'")
            con.execute("DELETE FROM daily_rollups WHERE measurement = 'simulated'")

    def export_parquet_with_duckdb(self, out_path: Path) -> bool:
        """Use optional DuckDB to export anonymized events to Parquet."""
        try:
            import duckdb  # type: ignore
        except ImportError:
            return False

        out_path.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(":memory:")
        try:
            con.execute("INSTALL sqlite; LOAD sqlite;")
        except Exception:
            # Fallback: copy rows through Python into DuckDB table
            with self.connect() as sq:
                rows = sq.execute(
                    """
                    SELECT id, agent_id, provider, model, session_id, parent_session_id, project_id,
                           timestamp, day_local, duration_ms, event_type,
                           input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
                           actual_usd, estimated_usd, pricing_version, status, measurement
                    FROM events
                    """
                ).fetchall()
            con.execute(
                """
                CREATE TABLE export_events (
                    id VARCHAR, agent_id VARCHAR, provider VARCHAR, model VARCHAR,
                    session_id VARCHAR, parent_session_id VARCHAR, project_id VARCHAR,
                    timestamp VARCHAR, day_local VARCHAR, duration_ms BIGINT, event_type VARCHAR,
                    input_tokens BIGINT, output_tokens BIGINT, cache_read_tokens BIGINT,
                    cache_write_tokens BIGINT, reasoning_tokens BIGINT,
                    actual_usd DOUBLE, estimated_usd DOUBLE, pricing_version VARCHAR,
                    status VARCHAR, measurement VARCHAR
                )
                """
            )
            if rows:
                con.executemany(
                    "INSERT INTO export_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [tuple(r) for r in rows],
                )
            con.execute(f"COPY export_events TO '{out_path.as_posix()}' (FORMAT PARQUET)")
            return True
        else:
            con.execute(
                f"""
                COPY (
                    SELECT id, agent_id, provider, model, session_id, parent_session_id, project_id,
                           timestamp, day_local, duration_ms, event_type,
                           input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
                           actual_usd, estimated_usd, pricing_version, status, measurement
                    FROM sqlite_scan('{self.db_path.as_posix()}', 'events')
                ) TO '{out_path.as_posix()}' (FORMAT PARQUET)
                """
            )
            return True
        finally:
            con.close()

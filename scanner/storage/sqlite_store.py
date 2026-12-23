"""SQLite WAL persistence, versioned migrations (v2), incremental & hourly rollups, and DuckDB export."""

from __future__ import annotations

import datetime as dt
import json
import shutil
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Optional

from scanner.pricing import PricingRegistry
from scanner.schemas import (
    AgentInstallation,
    ScanCheckpoint,
    ScanProgress,
    UsageEvent,
)

SCHEMA_VERSION = 3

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
    (
        2,
        """
        CREATE TABLE IF NOT EXISTS hourly_rollups (
            day_local TEXT NOT NULL,
            hour_local INTEGER NOT NULL,
            agent_id TEXT NOT NULL,
            project_id TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            measurement TEXT NOT NULL DEFAULT 'observed',
            event_count INTEGER NOT NULL DEFAULT 0,
            model_requests INTEGER NOT NULL DEFAULT 0,
            tool_calls INTEGER NOT NULL DEFAULT 0,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            cache_read_tokens INTEGER NOT NULL DEFAULT 0,
            cache_write_tokens INTEGER NOT NULL DEFAULT 0,
            reasoning_tokens INTEGER NOT NULL DEFAULT 0,
            estimated_usd REAL NOT NULL DEFAULT 0.0,
            PRIMARY KEY (day_local, hour_local, agent_id, project_id, model, measurement)
        );

        CREATE TABLE IF NOT EXISTS tool_category_rollups (
            day_local TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            project_id TEXT NOT NULL DEFAULT '',
            measurement TEXT NOT NULL DEFAULT 'observed',
            tool_category TEXT NOT NULL,
            count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (day_local, agent_id, project_id, measurement, tool_category)
        );

        CREATE TABLE IF NOT EXISTS model_evaluations (
            model_id TEXT PRIMARY KEY,
            task_success_rate REAL NOT NULL,
            avg_retries REAL NOT NULL DEFAULT 0.0,
            sample_size INTEGER NOT NULL DEFAULT 0,
            notes TEXT,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS local_benchmarks (
            id TEXT PRIMARY KEY,
            server_name TEXT NOT NULL,
            model_id TEXT NOT NULL,
            hardware_name TEXT NOT NULL,
            input_tps REAL NOT NULL,
            output_tps REAL NOT NULL,
            watts REAL,
            measured_at TEXT NOT NULL,
            notes TEXT
        );
        """,
    ),
    (
        3,
        """
        CREATE TABLE IF NOT EXISTS research_notebooks (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            dataset_version TEXT NOT NULL DEFAULT '1.0',
            pricing_version TEXT NOT NULL DEFAULT '',
            filters_json TEXT NOT NULL DEFAULT '{}',
            cells_json TEXT NOT NULL DEFAULT '[]',
            assumptions_json TEXT NOT NULL DEFAULT '[]',
            missing_data_summary TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS saved_scenarios (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            config_json TEXT NOT NULL DEFAULT '{}',
            result_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_daily_rollups_meas_day ON daily_rollups(measurement, day_local);
        CREATE INDEX IF NOT EXISTS idx_hourly_rollups_meas_day ON hourly_rollups(measurement, day_local);
        CREATE INDEX IF NOT EXISTS idx_events_meas_day ON events(measurement, day_local);
        CREATE INDEX IF NOT EXISTS idx_sessions_started ON sessions(measurement, started_at DESC);
        """,
    ),
]


def _day_hour_local_from_iso(ts_iso: str) -> tuple[str, int]:
    try:
        s = ts_iso[:-1] + "+00:00" if ts_iso.endswith("Z") else ts_iso
        d = dt.datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        loc = d.astimezone()
        return loc.date().isoformat(), loc.hour
    except ValueError:
        return ts_iso[:10], 0


class SQLiteStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_epoch = 0
        self._init_db()

    def bump_cache_epoch(self) -> None:
        self.cache_epoch += 1

    def connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path, timeout=15.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA foreign_keys = ON")
        return con

    def _ensure_column(self, con: sqlite3.Connection, table: str, col: str, ddl: str) -> None:
        cols = {r[1] for r in con.execute(f"PRAGMA table_info({table})").fetchall()}
        if col not in cols:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    def _init_db(self) -> None:
        with self.connect() as con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {r[0] for r in con.execute("SELECT version FROM schema_migrations").fetchall()}
            now = dt.datetime.now(dt.timezone.utc).isoformat()
            for ver, sql in MIGRATIONS:
                if ver not in applied:
                    if ver == 3 and self.db_path.exists() and self.db_path.stat().st_size > 0 and 2 in applied:
                        bak = self.db_path.with_suffix(".db.bak-v2")
                        if not bak.exists():
                            try:
                                shutil.copy2(self.db_path, bak)
                            except OSError:
                                pass
                    con.executescript(sql)
                    if ver == 2:
                        self._ensure_column(con, "events", "hour_local", "INTEGER NOT NULL DEFAULT 0")
                        self._ensure_column(con, "events", "pricing_confidence", "TEXT")
                        self._ensure_column(con, "events", "billing_mode", "TEXT DEFAULT 'standard'")
                        self._ensure_column(con, "daily_rollups", "priced_requests", "INTEGER NOT NULL DEFAULT 0")
                        self._ensure_column(con, "subscriptions", "currency", "TEXT NOT NULL DEFAULT 'USD'")
                        self._ensure_column(con, "subscriptions", "tax_rate_pct", "REAL NOT NULL DEFAULT 0.0")
                        self._ensure_column(con, "subscriptions", "fx_rate_to_usd", "REAL NOT NULL DEFAULT 1.0")
                        self._ensure_column(con, "subscriptions", "started_at", "TEXT")
                        self._ensure_column(con, "subscriptions", "ended_at", "TEXT")
                        self._ensure_column(con, "subscriptions", "allocation_method", "TEXT NOT NULL DEFAULT 'none'")
                        con.execute("CREATE INDEX IF NOT EXISTS idx_events_confidence ON events(pricing_confidence)")
                        con.execute("CREATE INDEX IF NOT EXISTS idx_events_provider ON events(provider)")
                        self._backfill_v2_rollups(con)
                    if ver == 3:
                        for col in (
                            "input_non_null",
                            "output_non_null",
                            "cache_read_non_null",
                            "cache_write_non_null",
                            "reasoning_non_null",
                            "actual_non_null",
                            "estimated_non_null",
                        ):
                            self._ensure_column(con, "daily_rollups", col, "INTEGER NOT NULL DEFAULT 0")
                        self._ensure_column(con, "scan_runs", "mode", "TEXT NOT NULL DEFAULT 'incremental'")
                        self._ensure_column(con, "scan_runs", "events_inserted", "INTEGER NOT NULL DEFAULT 0")
                        self._ensure_column(con, "scan_runs", "events_updated", "INTEGER NOT NULL DEFAULT 0")
                        self._ensure_column(con, "scan_runs", "duplicates_skipped", "INTEGER NOT NULL DEFAULT 0")
                        self._ensure_column(con, "scan_runs", "files_discovered", "INTEGER NOT NULL DEFAULT 0")
                        self._ensure_column(con, "scan_runs", "files_read", "INTEGER NOT NULL DEFAULT 0")
                        self._ensure_column(con, "scan_runs", "diagnostics_json", "TEXT NOT NULL DEFAULT '[]'")
                        self._backfill_v3_daily_rollups(con)
                    con.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)", (ver, now))
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS model_overrides (
                    raw_model TEXT PRIMARY KEY,
                    target_model_id TEXT NOT NULL,
                    provider TEXT,
                    reason TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS pricing_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    pricing_version TEXT NOT NULL,
                    before_priced INTEGER NOT NULL,
                    after_priced INTEGER NOT NULL,
                    unpriced_remaining INTEGER NOT NULL,
                    before_estimated_usd REAL NOT NULL,
                    after_estimated_usd REAL NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )

    def _backfill_v3_daily_rollups(self, con: sqlite3.Connection) -> None:
        existing_cnt = con.execute("SELECT COUNT(*) AS c FROM events").fetchone()["c"]
        if existing_cnt == 0:
            return
        con.execute("DELETE FROM daily_rollups")
        con.execute(
            """
            INSERT INTO daily_rollups(
                day_local, agent_id, project_id, model, measurement,
                event_count, model_requests, tool_calls, errors, retries,
                input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
                actual_usd, estimated_usd, priced_requests,
                input_non_null, output_non_null, cache_read_non_null, cache_write_non_null,
                reasoning_non_null, actual_non_null, estimated_non_null
            )
            SELECT
                day_local, agent_id, COALESCE(project_id, ''), COALESCE(model, ''), measurement,
                COUNT(*),
                SUM(CASE WHEN event_type = 'model_request' AND COALESCE(status, '') != 'user_turn' THEN 1 ELSE 0 END),
                SUM(CASE WHEN event_type IN ('tool_call','file_read','file_write','command') THEN 1 ELSE 0 END),
                SUM(CASE WHEN event_type = 'error' OR status = 'error' THEN 1 ELSE 0 END),
                SUM(CASE WHEN event_type = 'retry' THEN 1 ELSE 0 END),
                SUM(COALESCE(input_tokens, 0)),
                SUM(COALESCE(output_tokens, 0)),
                SUM(COALESCE(cache_read_tokens, 0)),
                SUM(COALESCE(cache_write_tokens, 0)),
                SUM(COALESCE(reasoning_tokens, 0)),
                SUM(COALESCE(actual_usd, 0.0)),
                SUM(COALESCE(estimated_usd, 0.0)),
                SUM(CASE WHEN event_type = 'model_request' AND COALESCE(status, '') != 'user_turn' AND estimated_usd IS NOT NULL THEN 1 ELSE 0 END),
                SUM(CASE WHEN input_tokens IS NOT NULL THEN 1 ELSE 0 END),
                SUM(CASE WHEN output_tokens IS NOT NULL THEN 1 ELSE 0 END),
                SUM(CASE WHEN cache_read_tokens IS NOT NULL THEN 1 ELSE 0 END),
                SUM(CASE WHEN cache_write_tokens IS NOT NULL THEN 1 ELSE 0 END),
                SUM(CASE WHEN reasoning_tokens IS NOT NULL THEN 1 ELSE 0 END),
                SUM(CASE WHEN actual_usd IS NOT NULL THEN 1 ELSE 0 END),
                SUM(CASE WHEN estimated_usd IS NOT NULL THEN 1 ELSE 0 END)
            FROM events
            GROUP BY day_local, agent_id, COALESCE(project_id, ''), COALESCE(model, ''), measurement
            """
        )

    def _backfill_v2_rollups(self, con: sqlite3.Connection) -> None:
        existing_cnt = con.execute("SELECT COUNT(*) AS c FROM events").fetchone()["c"]
        if existing_cnt == 0:
            return
        rows = con.execute(
            """
            SELECT id, agent_id, project_id, model, timestamp, day_local, event_type,
                   input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
                   estimated_usd, measurement, metadata_json
            FROM events
            """
        ).fetchall()
        hourly_acc: dict[tuple, list[Any]] = {}
        tool_acc: dict[tuple, int] = defaultdict(int)
        for r in rows:
            day_loc, hr = _day_hour_local_from_iso(r["timestamp"])
            key = (day_loc, hr, r["agent_id"], r["project_id"] or "", r["model"] or "", r["measurement"])
            acc = hourly_acc.get(key)
            if acc is None:
                acc = [0, 0, 0, 0, 0, 0, 0, 0, 0.0]
                hourly_acc[key] = acc
            acc[0] += 1
            if r["event_type"] == "model_request":
                acc[1] += 1
            is_tool = r["event_type"] in ("tool_call", "file_read", "file_write", "command")
            if is_tool:
                acc[2] += 1
                try:
                    cat = str(json.loads(r["metadata_json"] or "{}").get("toolCategory") or "other")
                except Exception:
                    cat = "other"
                tool_acc[(day_loc, r["agent_id"], r["project_id"] or "", r["measurement"], cat)] += 1
            acc[3] += r["input_tokens"] or 0
            acc[4] += r["output_tokens"] or 0
            acc[5] += r["cache_read_tokens"] or 0
            acc[6] += r["cache_write_tokens"] or 0
            acc[7] += r["reasoning_tokens"] or 0
            acc[8] += r["estimated_usd"] or 0.0

        con.executemany(
            """
            INSERT OR REPLACE INTO hourly_rollups(
                day_local, hour_local, agent_id, project_id, model, measurement,
                event_count, model_requests, tool_calls,
                input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, estimated_usd
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [(*k, *v) for k, v in hourly_acc.items()],
        )
        con.executemany(
            """
            INSERT OR REPLACE INTO tool_category_rollups(
                day_local, agent_id, project_id, measurement, tool_category, count
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [(*k, cnt) for k, cnt in tool_acc.items()],
        )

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
        """Insert events idempotently and batch-update sessions, daily_rollups, hourly_rollups, and tool_category_rollups."""
        batch = list(events)
        if not batch:
            return {"inserted": 0, "skipped": 0, "sessions_touched": 0}

        now = dt.datetime.now(dt.timezone.utc).isoformat()
        inserted = 0
        skipped = 0
        parent_links_updated = 0
        touched_sessions: set[str] = set()
        seen_projects: dict[str, Optional[str]] = {}
        codex_parent_candidates: dict[str, set[str]] = {}
        for ev in batch:
            if ev.agent_id == "codex" and ev.parent_session_id:
                codex_parent_candidates.setdefault(ev.session_id, set()).add(ev.parent_session_id)

        daily_acc: dict[tuple, list[Any]] = {}
        hourly_acc: dict[tuple, list[Any]] = {}
        tool_acc: dict[tuple, int] = defaultdict(int)

        with self.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            codex_parent_conflicts: set[str] = set()
            for session_id, parent_ids in codex_parent_candidates.items():
                if len(parent_ids) != 1:
                    codex_parent_conflicts.add(session_id)
                    continue
                parent_id = next(iter(parent_ids))
                session_row = con.execute(
                    """
                    SELECT parent_session_id
                    FROM sessions
                    WHERE session_id = ? AND agent_id = 'codex'
                    """,
                    (session_id,),
                ).fetchone()
                if session_row and session_row["parent_session_id"] not in (None, parent_id):
                    codex_parent_conflicts.add(session_id)
                    continue
                conflicting_event = con.execute(
                    """
                    SELECT 1
                    FROM events INDEXED BY idx_events_session
                    WHERE agent_id = 'codex'
                      AND session_id = ?
                      AND parent_session_id IS NOT NULL
                      AND parent_session_id != ?
                    LIMIT 1
                    """,
                    (session_id, parent_id),
                ).fetchone()
                if conflicting_event:
                    codex_parent_conflicts.add(session_id)

            for ev in batch:
                day_local, hour_local = _day_hour_local_from_iso(ev.timestamp)
                if ev.project_id:
                    seen_projects[ev.project_id] = ev.metadata.get("projectLabel") or ev.project_id

                cost_calc = ev.metadata.get("costCalculation") if isinstance(ev.metadata, dict) else None
                p_conf = cost_calc.get("pricingConfidence") if isinstance(cost_calc, dict) else None
                b_mode = cost_calc.get("billingMode") if isinstance(cost_calc, dict) else "standard"
                parent_session_id = ev.parent_session_id
                if ev.agent_id == "codex" and (
                    not parent_session_id
                    or codex_parent_candidates.get(ev.session_id) != {parent_session_id}
                    or ev.session_id in codex_parent_conflicts
                ):
                    parent_session_id = None

                copilot_usage_fingerprint = (
                    ev.session_id,
                    ev.timestamp,
                    ev.duration_ms,
                    ev.model,
                    ev.tokens.input,
                    ev.tokens.output,
                    ev.tokens.cache_read,
                    ev.tokens.cache_write,
                    ev.tokens.reasoning,
                )
                if (
                    ev.agent_id == "copilot"
                    and ev.event_type == "model_request"
                    and ev.source_schema_version == "copilot-session-store-v1"
                ):
                    existing_usage = con.execute(
                        """
                        SELECT id, metadata_json
                        FROM events
                        WHERE agent_id = 'copilot'
                          AND event_type = 'model_request'
                          AND session_id = ?
                          AND timestamp = ?
                          AND duration_ms IS ?
                          AND model IS ?
                          AND input_tokens IS ?
                          AND output_tokens IS ?
                          AND cache_read_tokens IS ?
                          AND cache_write_tokens IS ?
                          AND reasoning_tokens IS ?
                        LIMIT 1
                        """,
                        copilot_usage_fingerprint,
                    ).fetchone()
                    if existing_usage:
                        aiu_metadata = {
                            key: ev.metadata[key]
                            for key in ("copilotTotalNanoAiu", "copilotRequestMultiplier")
                            if key in ev.metadata
                        }
                        if aiu_metadata:
                            existing_metadata = json.loads(existing_usage["metadata_json"] or "{}")
                            if not isinstance(existing_metadata, dict):
                                raise ValueError("Stored Copilot event metadata must be a JSON object")
                            existing_metadata.update(aiu_metadata)
                            existing_metadata["copilotUsageStoreProvenance"] = (
                                "copilot.assistant_usage_events"
                            )
                            con.execute(
                                "UPDATE events SET metadata_json = ? WHERE id = ?",
                                (json.dumps(existing_metadata), existing_usage["id"]),
                            )
                        skipped += 1
                        continue

                cur = con.execute(
                    """
                    INSERT OR IGNORE INTO events(
                        id, agent_id, provider, model, session_id, parent_session_id, project_id,
                        timestamp, day_local, hour_local, duration_ms, event_type,
                        input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
                        actual_usd, estimated_usd, pricing_version, pricing_confidence, billing_mode, status,
                        source_record_id, source_schema_version, measurement, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ev.id,
                        ev.agent_id,
                        ev.provider,
                        ev.model,
                        ev.session_id,
                        parent_session_id,
                        ev.project_id,
                        ev.timestamp,
                        day_local,
                        hour_local,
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
                        p_conf,
                        b_mode,
                        ev.status,
                        ev.source_record_id,
                        ev.source_schema_version,
                        ev.measurement,
                        json.dumps(ev.metadata),
                    ),
                )
                if cur.rowcount == 0:
                    skipped += 1
                    if (
                        ev.agent_id == "codex"
                        and parent_session_id
                        and ev.session_id not in codex_parent_conflicts
                    ):
                        updated = con.execute(
                            """
                            UPDATE events
                            SET parent_session_id = ?
                            WHERE id = ?
                              AND agent_id = 'codex'
                              AND session_id = ?
                              AND source_record_id = ?
                              AND parent_session_id IS NULL
                            """,
                            (
                                parent_session_id,
                                ev.id,
                                ev.session_id,
                                ev.source_record_id,
                            ),
                        )
                        if updated.rowcount:
                            parent_links_updated += 1
                            touched_sessions.add(ev.session_id)
                    continue
                inserted += 1
                touched_sessions.add(ev.session_id)

                is_req = 1 if (ev.event_type == "model_request" and ev.status != "user_turn") else 0
                is_priced_req = 1 if (is_req and ev.cost.estimated_usd is not None) else 0
                is_tool = 1 if ev.event_type in ("tool_call", "file_read", "file_write", "command") else 0
                is_err = 1 if ev.event_type == "error" or ev.status == "error" else 0
                is_retry = 1 if ev.event_type == "retry" else 0

                d_key = (day_local, ev.agent_id, ev.project_id or "", ev.model or "", ev.measurement)
                d_row = daily_acc.get(d_key)
                if d_row is None:
                    d_row = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0.0, 0.0, 0, 0, 0, 0, 0, 0, 0, 0]
                    daily_acc[d_key] = d_row
                d_row[0] += 1
                d_row[1] += is_req
                d_row[2] += is_tool
                d_row[3] += is_err
                d_row[4] += is_retry
                d_row[5] += ev.tokens.input or 0
                d_row[6] += ev.tokens.output or 0
                d_row[7] += ev.tokens.cache_read or 0
                d_row[8] += ev.tokens.cache_write or 0
                d_row[9] += ev.tokens.reasoning or 0
                d_row[10] += ev.cost.actual_usd or 0.0
                d_row[11] += ev.cost.estimated_usd or 0.0
                d_row[12] += is_priced_req
                if ev.tokens.input is not None:
                    d_row[13] += 1
                if ev.tokens.output is not None:
                    d_row[14] += 1
                if ev.tokens.cache_read is not None:
                    d_row[15] += 1
                if ev.tokens.cache_write is not None:
                    d_row[16] += 1
                if ev.tokens.reasoning is not None:
                    d_row[17] += 1
                if ev.cost.actual_usd is not None:
                    d_row[18] += 1
                if ev.cost.estimated_usd is not None:
                    d_row[19] += 1

                h_key = (day_local, hour_local, ev.agent_id, ev.project_id or "", ev.model or "", ev.measurement)
                h_row = hourly_acc.get(h_key)
                if h_row is None:
                    h_row = [0, 0, 0, 0, 0, 0, 0, 0, 0.0]
                    hourly_acc[h_key] = h_row
                h_row[0] += 1
                h_row[1] += is_req
                h_row[2] += is_tool
                h_row[3] += ev.tokens.input or 0
                h_row[4] += ev.tokens.output or 0
                h_row[5] += ev.tokens.cache_read or 0
                h_row[6] += ev.tokens.cache_write or 0
                h_row[7] += ev.tokens.reasoning or 0
                h_row[8] += ev.cost.estimated_usd or 0.0

                if is_tool:
                    cat = str(ev.metadata.get("toolCategory") or "other")
                    tool_acc[(day_local, ev.agent_id, ev.project_id or "", ev.measurement, cat)] += 1

            if daily_acc:
                con.executemany(
                    """
                    INSERT INTO daily_rollups(
                        day_local, agent_id, project_id, model, measurement,
                        event_count, model_requests, tool_calls, errors, retries,
                        input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
                        actual_usd, estimated_usd, priced_requests,
                        input_non_null, output_non_null, cache_read_non_null, cache_write_non_null,
                        reasoning_non_null, actual_non_null, estimated_non_null
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(day_local, agent_id, project_id, model, measurement) DO UPDATE SET
                        event_count = event_count + excluded.event_count,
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
                        estimated_usd = estimated_usd + excluded.estimated_usd,
                        priced_requests = priced_requests + excluded.priced_requests,
                        input_non_null = input_non_null + excluded.input_non_null,
                        output_non_null = output_non_null + excluded.output_non_null,
                        cache_read_non_null = cache_read_non_null + excluded.cache_read_non_null,
                        cache_write_non_null = cache_write_non_null + excluded.cache_write_non_null,
                        reasoning_non_null = reasoning_non_null + excluded.reasoning_non_null,
                        actual_non_null = actual_non_null + excluded.actual_non_null,
                        estimated_non_null = estimated_non_null + excluded.estimated_non_null
                    """,
                    [(*k, *v) for k, v in daily_acc.items()],
                )


            if hourly_acc:
                con.executemany(
                    """
                    INSERT INTO hourly_rollups(
                        day_local, hour_local, agent_id, project_id, model, measurement,
                        event_count, model_requests, tool_calls,
                        input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens, estimated_usd
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(day_local, hour_local, agent_id, project_id, model, measurement) DO UPDATE SET
                        event_count = event_count + excluded.event_count,
                        model_requests = model_requests + excluded.model_requests,
                        tool_calls = tool_calls + excluded.tool_calls,
                        input_tokens = input_tokens + excluded.input_tokens,
                        output_tokens = output_tokens + excluded.output_tokens,
                        cache_read_tokens = cache_read_tokens + excluded.cache_read_tokens,
                        cache_write_tokens = cache_write_tokens + excluded.cache_write_tokens,
                        reasoning_tokens = reasoning_tokens + excluded.reasoning_tokens,
                        estimated_usd = estimated_usd + excluded.estimated_usd
                    """,
                    [(*k, *v) for k, v in hourly_acc.items()],
                )

            if tool_acc:
                con.executemany(
                    """
                    INSERT INTO tool_category_rollups(
                        day_local, agent_id, project_id, measurement, tool_category, count
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(day_local, agent_id, project_id, measurement, tool_category) DO UPDATE SET
                        count = count + excluded.count
                    """,
                    [(*k, cnt) for k, cnt in tool_acc.items()],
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

        if daily_acc or parent_links_updated:
            self.bump_cache_epoch()

        return {"inserted": inserted, "skipped": skipped, "sessions_touched": len(touched_sessions)}

    def list_model_overrides(self) -> dict[str, dict[str, Any]]:
        with self.connect() as con:
            rows = con.execute("SELECT raw_model, target_model_id, provider, reason, created_at FROM model_overrides").fetchall()
            return {r["raw_model"]: dict(r) for r in rows}

    def upsert_model_override(
        self, raw_model: str, target_model_id: str, provider: Optional[str] = None, reason: Optional[str] = None
    ) -> None:
        now = dt.datetime.now(tz=dt.timezone.utc).isoformat()
        with self.connect() as con:
            con.execute(
                """
                INSERT INTO model_overrides (raw_model, target_model_id, provider, reason, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(raw_model) DO UPDATE SET
                    target_model_id=excluded.target_model_id,
                    provider=excluded.provider,
                    reason=excluded.reason,
                    created_at=excluded.created_at
                """,
                (raw_model.strip().lower(), target_model_id.strip().lower(), provider, reason, now),
            )

    def delete_model_override(self, raw_model: str) -> None:
        with self.connect() as con:
            con.execute("DELETE FROM model_overrides WHERE raw_model = ?", (raw_model.strip().lower(),))

    def load_effective_pricing(self, pricing: Optional[PricingRegistry] = None) -> PricingRegistry:
        base = pricing or PricingRegistry.load()
        with self.connect() as con:
            cp_rows = con.execute("SELECT * FROM custom_prices").fetchall()
            custom = {
                r["model_id"].lower(): {
                    "id": r["model_id"],
                    "provider": r["provider"],
                    "inputPer1M": r["input_per_1m"],
                    "outputPer1M": r["output_per_1m"],
                    "cacheReadPer1M": r["cache_read_per_1m"],
                    "cacheWritePer1M": r["cache_write_per_1m"],
                    "effectiveDate": r["effective_date"],
                    "source": r["source"],
                }
                for r in cp_rows
            }
            ov_rows = con.execute("SELECT raw_model, target_model_id, provider, reason, created_at FROM model_overrides").fetchall()
            overrides = {r["raw_model"].lower(): dict(r) for r in ov_rows}
        return PricingRegistry(
            {"version": base.version, "currency": base.currency, "updatedAt": base.updated_at, "models": base.models, "currencyRatesToUsd": base.currency_rates},
            custom_prices={**base.custom_prices, **custom},
            model_overrides={**base.model_overrides, **overrides},
        )

    def reprice_events(
        self,
        pricing: Optional[PricingRegistry] = None,
        *,
        agent_id: Optional[str] = None,
        unpriced_only: bool = False,
    ) -> dict[str, Any]:
        """Re-evaluate historical model_request events with current/historical pricing registry and rebuild rollups."""
        eff_pricing = self.load_effective_pricing(pricing)
        updated = 0
        unpriced = 0
        touched_sessions: set[str] = set()
        now = dt.datetime.now(tz=dt.timezone.utc).isoformat()
        with self.connect() as con:
            before_row = con.execute(
                """
                SELECT
                    SUM(CASE WHEN estimated_usd IS NOT NULL THEN 1 ELSE 0 END) AS priced_cnt,
                    SUM(COALESCE(estimated_usd, 0.0)) AS est_usd
                FROM events WHERE event_type = 'model_request' AND measurement != 'simulated'
                """
            ).fetchone()
            before_priced = int(before_row["priced_cnt"] or 0)
            before_est = float(before_row["est_usd"] or 0.0)

            clauses = ["event_type = 'model_request'", "(input_tokens IS NOT NULL OR output_tokens IS NOT NULL)"]
            params: list[Any] = []
            if agent_id:
                clauses.append("agent_id = ?")
                params.append(agent_id)
            if unpriced_only:
                clauses.append("estimated_usd IS NULL")

            rows = con.execute(
                f"""
                SELECT id, session_id, provider, model, timestamp, input_tokens, output_tokens,
                       cache_read_tokens, cache_write_tokens, reasoning_tokens, metadata_json
                FROM events
                WHERE {' AND '.join(clauses)}
                """,
                params,
            ).fetchall()

            ev_updates = []
            for r in rows:
                meta = json.loads(r["metadata_json"] or "{}")
                ctx_sz = meta.get("contextSizeTokens")
                if r["provider"] == "local":
                    calc_est = 0.0
                    calc_ver = eff_pricing.version
                    calc_conf = "exact"
                    calc_mode = "local"
                    calc_prov = "local"
                    meta["costCalculation"] = {
                        "provider": "local",
                        "pricingConfidence": "exact",
                        "billingMode": "local",
                        "formula": "Local inference ($0.00)",
                    }
                    updated += 1
                else:
                    calc = eff_pricing.calculate(
                        r["model"],
                        input_tokens=int(r["input_tokens"] or 0),
                        output_tokens=int(r["output_tokens"] or 0),
                        cache_read_tokens=int(r["cache_read_tokens"] or 0),
                        cache_write_tokens=int(r["cache_write_tokens"] or 0),
                        reasoning_tokens=int(r["reasoning_tokens"] or 0),
                        context_tokens=int(ctx_sz) if ctx_sz else None,
                        event_timestamp=r["timestamp"],
                    )
                    meta["costCalculation"] = calc.to_metadata()
                    calc_est = calc.estimated_usd
                    calc_ver = calc.pricing_version
                    calc_conf = calc.pricing_confidence
                    calc_mode = calc.billing_mode
                    calc_prov = calc.provider
                    if calc_est is None:
                        unpriced += 1
                    else:
                        updated += 1
                touched_sessions.add(r["session_id"])
                ev_updates.append((
                    calc_est,
                    calc_ver,
                    calc_conf,
                    calc_mode,
                    calc_prov,
                    json.dumps(meta),
                    r["id"],
                ))

            con.executemany(
                """
                UPDATE events
                SET estimated_usd = ?, pricing_version = ?, pricing_confidence = ?, billing_mode = ?,
                    provider = COALESCE(provider, ?), metadata_json = ?
                WHERE id = ?
                """,
                ev_updates,
            )

            self._backfill_v3_daily_rollups(con)
            self._recompute_sessions(con, touched_sessions)

            after_row = con.execute(
                """
                SELECT
                    SUM(CASE WHEN estimated_usd IS NOT NULL THEN 1 ELSE 0 END) AS priced_cnt,
                    SUM(COALESCE(estimated_usd, 0.0)) AS est_usd
                FROM events WHERE event_type = 'model_request' AND measurement != 'simulated'
                """
            ).fetchone()
            after_priced = int(after_row["priced_cnt"] or 0)
            after_est = float(after_row["est_usd"] or 0.0)

            con.execute(
                """
                INSERT INTO pricing_snapshots (
                    pricing_version, before_priced, after_priced, unpriced_remaining,
                    before_estimated_usd, after_estimated_usd, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (eff_pricing.version, before_priced, after_priced, unpriced, before_est, after_est, now),
            )
        self.bump_cache_epoch()
        return {
            "repriced": updated,
            "unpriced": unpriced,
            "sessionsUpdated": len(touched_sessions),
            "beforePriced": before_priced,
            "afterPriced": after_priced,
            "beforeEstimatedUsd": round(before_est, 4),
            "afterEstimatedUsd": round(after_est, 4),
            "pricingVersion": eff_pricing.version,
        }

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
                    SUM(CASE WHEN event_type = 'model_request' AND COALESCE(status, '') != 'user_turn' THEN 1 ELSE 0 END) AS model_requests,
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
                    parent_session_id = COALESCE(excluded.parent_session_id, sessions.parent_session_id),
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
                    run_id, status, mode, agents_discovered, files_examined, files_discovered, files_read,
                    sessions_imported, events_processed, events_inserted, events_updated, duplicates_skipped,
                    unsupported_records, elapsed_ms, diagnostics_json, error, started_at, finished_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    mode = excluded.mode,
                    agents_discovered = excluded.agents_discovered,
                    files_examined = excluded.files_examined,
                    files_discovered = excluded.files_discovered,
                    files_read = excluded.files_read,
                    sessions_imported = excluded.sessions_imported,
                    events_processed = excluded.events_processed,
                    events_inserted = excluded.events_inserted,
                    events_updated = excluded.events_updated,
                    duplicates_skipped = excluded.duplicates_skipped,
                    unsupported_records = excluded.unsupported_records,
                    elapsed_ms = excluded.elapsed_ms,
                    diagnostics_json = excluded.diagnostics_json,
                    error = excluded.error,
                    finished_at = excluded.finished_at
                """,
                (
                    prog.run_id,
                    prog.status,
                    prog.mode,
                    prog.agents_discovered,
                    prog.files_examined,
                    prog.files_discovered,
                    prog.files_read,
                    prog.sessions_imported,
                    prog.events_processed,
                    prog.events_inserted,
                    prog.events_updated,
                    prog.duplicates_skipped,
                    prog.unsupported_records,
                    prog.elapsed_ms,
                    json.dumps(prog.diagnostics[-50:]),
                    prog.error,
                    started_at,
                    finished_at,
                ),
            )
        self.bump_cache_epoch()

    def clear_all_data(self, keep_settings: bool = True) -> None:
        with self.connect() as con:
            for tbl in (
                "events", "sessions", "daily_rollups", "hourly_rollups",
                "tool_category_rollups", "projects", "checkpoints", "installations", "scan_runs",
            ):
                con.execute(f"DELETE FROM {tbl}")
            if not keep_settings:
                for tbl in (
                    "subscriptions", "custom_prices", "model_evaluations",
                    "local_benchmarks", "research_notebooks", "saved_scenarios", "app_settings",
                ):
                    con.execute(f"DELETE FROM {tbl}")
        self.bump_cache_epoch()

    def delete_simulated_data(self) -> None:
        with self.connect() as con:
            for tbl in ("events", "sessions", "daily_rollups", "hourly_rollups", "tool_category_rollups"):
                con.execute(f"DELETE FROM {tbl} WHERE measurement = 'simulated'")
        self.bump_cache_epoch()

    def export_parquet_with_duckdb(self, out_path: Path) -> bool:
        """Use optional DuckDB to export anonymized events to Parquet."""
        try:
            import duckdb  # type: ignore
        except ImportError:
            return False

        out_path.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(":memory:")
        try:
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
        finally:
            con.close()

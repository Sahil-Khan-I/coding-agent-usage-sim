"""Adapter-specific historical reconciliation comparing source storage vs SQLite database."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Optional

from scanner.adapters.base import DiscoveryContext
from scanner.adapters.registry import build_adapters
from scanner.parsers.readers import open_sqlite_readonly, parse_timestamp_iso
from scanner.pricing import PricingRegistry
from scanner.storage.sqlite_store import SQLiteStore


def _count_source_for_agent(agent_id: str, data_paths: list[str]) -> dict[str, Any]:
    """Independently inspect source files/DBs for an agent without modifying them."""
    files_discovered = 0
    sessions: set[str] = set()
    usable_sessions: set[str] = set()
    unsupported_sessions = 0
    inaccessible_sessions = 0
    timestamps: list[str] = []
    notes: list[str] = []

    paths = [Path(p) for p in data_paths]

    if agent_id == "codex":
        rollout_files: list[Path] = []
        for base in paths:
            for sub in ("sessions", "archived_sessions"):
                sd = base / sub
                if sd.is_dir():
                    rollout_files.extend(sd.rglob("*.jsonl"))
            if not (base / "sessions").is_dir() and not (base / "archived_sessions").is_dir() and base.is_dir():
                rollout_files.extend(base.rglob("*.jsonl"))
        files_discovered += len(rollout_files)
        for rf in rollout_files:
            sid = f"codex_{rf.stem}"
            sessions.add(sid)
            usable_sessions.add(sid)

        for base in paths:
            for db_name in ("state_5.sqlite", "state_4.sqlite", "state.sqlite"):
                dbp = base / db_name
                if not dbp.is_file():
                    continue
                files_discovered += 1
                con = open_sqlite_readonly(dbp)
                if not con:
                    inaccessible_sessions += 1
                    continue
                try:
                    cur = con.cursor()
                    if cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='threads'").fetchone():
                        for tid, rp, created_at, updated_at in cur.execute(
                            "SELECT id, rollout_path, created_at, updated_at FROM threads"
                        ):
                            sid = f"codex_{Path(str(rp)).stem}" if rp else f"codex_{tid}"
                            sessions.add(sid)
                            usable_sessions.add(sid)
                            ts = parse_timestamp_iso(created_at or updated_at)
                            if ts:
                                timestamps.append(ts)
                except sqlite3.Error:
                    pass
                finally:
                    con.close()
        if len(sessions) > len(rollout_files):
            notes.append(
                f"{len(sessions) - len(rollout_files)} older Codex thread(s) exist in state_5.sqlite whose rollout JSONL files are no longer on disk (summary-only metadata imported; per-request token splits unavailable)."
            )

    elif agent_id == "claude_code":
        for base in paths:
            if not base.is_dir():
                continue
            pdir = base / "projects" if (base / "projects").is_dir() else base
            if pdir.is_dir():
                for jf in list(pdir.glob("*/*.jsonl")) + list(pdir.glob("*/*/subagents/*.jsonl")):
                    files_discovered += 1
                    sid = f"cc_{jf.stem}"
                    sessions.add(sid)
                    usable_sessions.add(sid)

    elif agent_id == "copilot":
        for base in paths:
            ss = base / "session-state"
            if ss.is_dir():
                for jf in ss.glob("*/events.jsonl"):
                    files_discovered += 1
                    sid = f"copilot_{jf.parent.name}"
                    sessions.add(sid)
                    usable_sessions.add(sid)
            gs = base / "emptyWindowChatSessions"
            if gs.is_dir():
                for jf in gs.glob("*.json"):
                    files_discovered += 1
                    sessions.add(f"copilot_vscode_{jf.stem}")

    elif agent_id == "opencode":
        for base in paths:
            for db_name in ("opencode.db", "storage.db"):
                dbp = base / db_name
                if not dbp.is_file():
                    continue
                files_discovered += 1
                con = open_sqlite_readonly(dbp)
                if con:
                    try:
                        cur = con.cursor()
                        if cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='session'").fetchone():
                            for (sid_raw, tc) in cur.execute("SELECT id, time_created FROM session"):
                                sid = f"opencode_{sid_raw}"
                                sessions.add(sid)
                                usable_sessions.add(sid)
                                ts = parse_timestamp_iso(tc)
                                if ts:
                                    timestamps.append(ts)
                    except sqlite3.Error:
                        pass
                    finally:
                        con.close()
            sdir = base / "storage" / "session"
            if sdir.is_dir():
                for jf in sdir.rglob("*.json"):
                    files_discovered += 1
                    sid = f"opencode_{jf.stem}"
                    sessions.add(sid)
                    usable_sessions.add(sid)

    elif agent_id == "cursor":
        for base in paths:
            ai_db = base / "ai-tracking" / "ai-code-tracking.db"
            if ai_db.is_file():
                files_discovered += 1
                con = open_sqlite_readonly(ai_db)
                if con:
                    try:
                        cur = con.cursor()
                        if cur.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='conversation_summaries'").fetchone():
                            cnt = cur.execute("SELECT COUNT(*) FROM conversation_summaries").fetchone()[0]
                            for idx in range(int(cnt)):
                                sid = f"cursor_cs_{idx}"
                                sessions.add(sid)
                                usable_sessions.add(sid)
                    except sqlite3.Error:
                        pass
                    finally:
                        con.close()
            vscdb = base / "globalStorage" / "state.vscdb"
            if vscdb.is_file():
                files_discovered += 1
                con = open_sqlite_readonly(vscdb)
                if con:
                    try:
                        for (k,) in con.execute("SELECT key FROM cursorDiskKV WHERE key LIKE 'composerData:%'"):
                            cid = str(k).split(":", 1)[-1]
                            sid = f"cursor_{cid}"
                            sessions.add(sid)
                            usable_sessions.add(sid)
                    except sqlite3.Error:
                        pass
                    finally:
                        con.close()
        notes.append("Cursor local SQLite stores session metadata and model names without exact token counts.")

    elif agent_id == "antigravity":
        for base in paths:
            cs_db = base / "conversation_summaries.db"
            if cs_db.is_file():
                files_discovered += 1
                con = open_sqlite_readonly(cs_db)
                if con:
                    try:
                        for (cid,) in con.execute("SELECT conversation_id FROM conversation_summaries"):
                            sid = f"ag_{cid}"
                            sessions.add(sid)
                            usable_sessions.add(sid)
                    except sqlite3.Error:
                        pass
                    finally:
                        con.close()
        notes.append("Antigravity conversation_summaries.db provides session metadata without token telemetry.")

    elif agent_id == "gemini_cli":
        for base in paths:
            tdir = base / "tmp"
            if tdir.is_dir():
                for cf in tdir.glob("*/chats/*.json"):
                    files_discovered += 1
                    sid = f"gemini_{cf.stem}"
                    sessions.add(sid)
                    usable_sessions.add(sid)

    elif agent_id == "ollama":
        for base in paths:
            mdir = base / "models" / "manifests"
            if mdir.is_dir():
                for mf in mdir.rglob("*"):
                    if mf.is_file():
                        files_discovered += 1
                        sid = f"ollama_{mf.parent.name}"
                        sessions.add(sid)
                        usable_sessions.add(sid)
        notes.append("Ollama manifests record installed models without per-turn token logs.")

    return {
        "sourceFilesDiscovered": files_discovered,
        "sourceSessionsDiscovered": len(sessions),
        "sourceSessionsUsable": len(usable_sessions),
        "unsupportedSessions": unsupported_sessions,
        "inaccessibleSessions": inaccessible_sessions,
        "sourceEarliest": min(timestamps) if timestamps else None,
        "sourceLatest": max(timestamps) if timestamps else None,
        "notes": notes,
    }


def reconcile_agents(
    store: SQLiteStore,
    ctx: Optional[DiscoveryContext] = None,
    pricing: Optional[PricingRegistry] = None,
) -> dict[str, Any]:
    c = ctx or DiscoveryContext()
    adapters = build_adapters(pricing)
    rows: list[dict[str, Any]] = []

    with store.connect() as con:
        db_sess_rows = con.execute(
            """
            SELECT
                agent_id,
                COUNT(*) AS imported_sessions,
                SUM(CASE WHEN model_requests > 0 AND input_tokens IS NOT NULL THEN 1 ELSE 0 END) AS full_sessions,
                SUM(CASE WHEN input_tokens IS NULL THEN 1 ELSE 0 END) AS partial_sessions,
                MIN(started_at) AS earliest_session,
                MAX(started_at) AS latest_session
            FROM sessions
            WHERE measurement != 'simulated'
            GROUP BY agent_id
            """
        ).fetchall()
        db_sess_map = {r["agent_id"]: dict(r) for r in db_sess_rows}

        db_ev_rows = con.execute(
            """
            SELECT
                agent_id,
                COUNT(*) AS total_events,
                SUM(CASE WHEN event_type = 'model_request' THEN 1 ELSE 0 END) AS model_requests,
                SUM(CASE WHEN event_type = 'model_request' AND (input_tokens IS NOT NULL OR output_tokens IS NOT NULL) THEN 1 ELSE 0 END) AS requests_with_tokens,
                SUM(CASE WHEN event_type = 'model_request' AND model IS NOT NULL AND model != '' AND model != 'unknown' THEN 1 ELSE 0 END) AS requests_with_model,
                SUM(CASE WHEN event_type = 'model_request' AND estimated_usd IS NOT NULL THEN 1 ELSE 0 END) AS requests_priced
            FROM events
            WHERE measurement != 'simulated'
            GROUP BY agent_id
            """
        ).fetchall()
        db_ev_map = {r["agent_id"]: dict(r) for r in db_ev_rows}

    for adapter in adapters:
        installations = adapter.discover(c)
        if not installations and adapter.id not in db_sess_map:
            continue

        data_paths: list[str] = []
        for inst in installations:
            data_paths.extend(inst.data_paths)

        src = _count_source_for_agent(adapter.id, data_paths)
        dbs = db_sess_map.get(adapter.id, {})
        dbe = db_ev_map.get(adapter.id, {})

        imported = int(dbs.get("imported_sessions") or 0)
        src_disc = int(src["sourceSessionsDiscovered"])
        discrepancy = src_disc - imported
        reasons = list(src["notes"])
        if discrepancy > 0:
            reasons.append(f"{discrepancy} discovered source session(s) not yet imported into SQLite (run backfill or scan).")
        elif discrepancy < 0:
            reasons.append(f"{abs(discrepancy)} session(s) exist in SQLite from prior scans whose source files were later removed.")

        rows.append({
            "agentId": adapter.id,
            "name": adapter.name,
            "installed": bool(installations),
            "sourceFilesDiscovered": src["sourceFilesDiscovered"],
            "sourceSessionsDiscovered": src_disc,
            "sourceSessionsUsable": src["sourceSessionsUsable"],
            "sessionsImported": imported,
            "sessionsFull": int(dbs.get("full_sessions") or 0),
            "sessionsPartial": int(dbs.get("partial_sessions") or 0),
            "unsupportedSessions": src["unsupportedSessions"],
            "inaccessibleSessions": src["inaccessibleSessions"],
            "discrepancyCount": discrepancy,
            "earliestAvailableSession": dbs.get("earliest_session") or src["sourceEarliest"],
            "latestAvailableSession": dbs.get("latest_session") or src["sourceLatest"],
            "modelRequests": int(dbe.get("model_requests") or 0),
            "requestsWithTokens": int(dbe.get("requests_with_tokens") or 0),
            "requestsWithModel": int(dbe.get("requests_with_model") or 0),
            "requestsPriced": int(dbe.get("requests_priced") or 0),
            "reasons": reasons,
        })

    return {"agents": rows}

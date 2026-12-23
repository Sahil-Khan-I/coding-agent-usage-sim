"""Phase 3 analytics: activity calendar, day drilldown, live feed, data sources, waterfall, wrapped recap, notebooks & scenarios."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from typing import Any, Optional

from scanner.adapters.base import DiscoveryContext
from scanner.adapters.registry import build_adapters
from scanner.analysis.queries import get_overview
from scanner.pricing import PricingRegistry
from scanner.storage.sqlite_store import SQLiteStore

_SUMMARY_ONLY_TOKEN_SQL = (
    "CASE WHEN json_valid(e.metadata_json) "
    "THEN COALESCE(CAST(json_extract(e.metadata_json, '$.totalTokensSummaryOnly') AS INTEGER), 0) "
    "ELSE 0 END"
)


def get_activity_calendar(
    store: SQLiteStore,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    agent_id: Optional[str] = None,
    model: Optional[str] = None,
    project_id: Optional[str] = None,
    include_simulated: bool = False,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if not include_simulated:
        clauses.append("r.measurement != 'simulated'")
    if date_from:
        clauses.append("r.day_local >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("r.day_local <= ?")
        params.append(date_to)
    if agent_id:
        clauses.append("r.agent_id = ?")
        params.append(agent_id)
    if model:
        clauses.append("r.model = ?")
        params.append(model)
    if project_id:
        clauses.append("r.project_id = ?")
        params.append(project_id)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""

    with store.connect() as con:
        event_clauses = ["e.event_type = 'session_start'"]
        event_params: list[Any] = []
        if not include_simulated:
            event_clauses.append("e.measurement != 'simulated'")
        if date_from:
            event_clauses.append("e.day_local >= ?")
            event_params.append(date_from)
        if date_to:
            event_clauses.append("e.day_local <= ?")
            event_params.append(date_to)
        if agent_id:
            event_clauses.append("e.agent_id = ?")
            event_params.append(agent_id)
        if model:
            event_clauses.append("e.model = ?")
            event_params.append(model)
        if project_id:
            event_clauses.append("e.project_id = ?")
            event_params.append(project_id)
        summary_rows = con.execute(
            f"""
            SELECT e.day_local AS day, SUM({_SUMMARY_ONLY_TOKEN_SQL}) AS tokens
            FROM events e
            WHERE {" AND ".join(event_clauses)}
            GROUP BY e.day_local
            """,
            event_params,
        ).fetchall()
        summary_by_day = {r["day"]: int(r["tokens"] or 0) for r in summary_rows}

        daily_rows = con.execute(
            f"""
            SELECT
                r.day_local AS day,
                SUM(r.input_tokens + r.output_tokens + r.cache_read_tokens + r.cache_write_tokens) AS tokens,
                SUM(r.input_tokens) AS input_tokens,
                SUM(r.output_tokens) AS output_tokens,
                SUM(r.cache_read_tokens) AS cache_read_tokens,
                SUM(r.model_requests) AS requests,
                SUM(r.tool_calls) AS tool_calls,
                SUM(r.estimated_usd) AS estimated_usd,
                SUM(r.priced_requests) AS priced_requests,
                SUM(r.event_count) AS events
            FROM daily_rollups r
            {where}
            GROUP BY r.day_local
            ORDER BY r.day_local ASC
            """,
            params,
        ).fetchall()

        hourly_rows = con.execute(
            f"""
            SELECT
                r.day_local AS day,
                r.hour_local AS hour,
                SUM(r.model_requests) AS requests,
                SUM(r.input_tokens + r.output_tokens + r.cache_read_tokens) AS tokens,
                SUM(r.estimated_usd) AS estimated_usd
            FROM hourly_rollups r
            {where}
            GROUP BY r.day_local, r.hour_local
            """,
            params,
        ).fetchall()

        s_clauses = ["started_at IS NOT NULL"]
        s_params: list[Any] = []
        if not include_simulated:
            s_clauses.append("measurement != 'simulated'")
        if agent_id:
            s_clauses.append("agent_id = ?")
            s_params.append(agent_id)
        if project_id:
            s_clauses.append("project_id = ?")
            s_params.append(project_id)
        if date_from:
            s_clauses.append("substr(started_at, 1, 10) >= ?")
            s_params.append(date_from)
        if date_to:
            s_clauses.append("substr(started_at, 1, 10) <= ?")
            s_params.append(date_to)
        sess_rows = con.execute(
            f"""
            SELECT substr(started_at, 1, 10) AS day, COUNT(*) AS sessions, SUM(COALESCE(duration_ms, 0)) AS duration_ms
            FROM sessions
            WHERE {" AND ".join(s_clauses)}
            GROUP BY substr(started_at, 1, 10)
            """,
            s_params,
        ).fetchall()

    sess_map = {r["day"]: (int(r["sessions"] or 0), int(r["duration_ms"] or 0)) for r in sess_rows}
    days: list[dict[str, Any]] = []
    for r in daily_rows:
        sc, dm = sess_map.get(r["day"], (0, 0))
        try:
            wd = dt.date.fromisoformat(r["day"]).weekday()
        except ValueError:
            wd = 0
        days.append({
            "day": r["day"],
            "weekday": wd,
            "tokens": int(r["tokens"] or 0) + summary_by_day.get(r["day"], 0),
            "summaryOnlyTokens": summary_by_day.get(r["day"], 0),
            "inputTokens": int(r["input_tokens"] or 0),
            "outputTokens": int(r["output_tokens"] or 0),
            "cacheReadTokens": int(r["cache_read_tokens"] or 0),
            "requests": int(r["requests"] or 0),
            "pricedRequests": int(r["priced_requests"] or 0),
            "toolCalls": int(r["tool_calls"] or 0),
            "events": int(r["events"] or 0),
            "sessions": sc,
            "durationMs": dm,
            "estimatedUsd": round(float(r["estimated_usd"] or 0.0), 4),
        })

    # 7 (Mon=0..Sun=6) x 24 hour matrix
    matrix: dict[tuple[int, int], list[float]] = {}
    for r in hourly_rows:
        try:
            wd = dt.date.fromisoformat(r["day"]).weekday()
        except ValueError:
            continue
        hr = int(r["hour"] or 0)
        key = (wd, hr)
        cur = matrix.get(key)
        if cur is None:
            cur = [0, 0, 0.0]
            matrix[key] = cur
        cur[0] += int(r["requests"] or 0)
        cur[1] += int(r["tokens"] or 0)
        cur[2] += float(r["estimated_usd"] or 0.0)

    heatmap = [
        {"weekday": wd, "hour": hr, "requests": int(v[0]), "tokens": int(v[1]), "estimatedUsd": round(v[2], 4)}
        for (wd, hr), v in sorted(matrix.items())
    ]

    return {
        "days": days,
        "dayHourHeatmap": heatmap,
        "totalActiveDays": len(days),
    }


def get_day_drilldown(store: SQLiteStore, day: str, include_simulated: bool = False) -> dict[str, Any]:
    meas_cond = "" if include_simulated else "AND r.measurement != 'simulated'"
    event_meas_cond = "" if include_simulated else "AND e.measurement != 'simulated'"
    with store.connect() as con:
        agents = con.execute(
            f"""
            SELECT r.agent_id, SUM(r.model_requests) AS requests, SUM(r.tool_calls) AS tool_calls,
                   SUM(r.input_tokens + r.output_tokens + r.cache_read_tokens) AS tokens,
                   SUM(r.estimated_usd) AS estimated_usd, SUM(r.priced_requests) AS priced_requests
            FROM daily_rollups r
            WHERE r.day_local = ? {meas_cond}
            GROUP BY r.agent_id
            ORDER BY tokens DESC, requests DESC
            """,
            (day,),
        ).fetchall()
        summary_agent_rows = con.execute(
            f"""
            SELECT e.agent_id, SUM({_SUMMARY_ONLY_TOKEN_SQL}) AS tokens
            FROM events e
            WHERE e.day_local = ? AND e.event_type = 'session_start' {event_meas_cond}
            GROUP BY e.agent_id
            """,
            (day,),
        ).fetchall()
        summary_by_agent = {r["agent_id"]: int(r["tokens"] or 0) for r in summary_agent_rows}
        summary_only_tokens = sum(summary_by_agent.values())

        models = con.execute(
            f"""
            SELECT r.model, SUM(r.model_requests) AS requests,
                   SUM(r.input_tokens + r.output_tokens + r.cache_read_tokens) AS tokens,
                   SUM(r.estimated_usd) AS estimated_usd, SUM(r.priced_requests) AS priced_requests
            FROM daily_rollups r
            WHERE r.day_local = ? AND r.model != '' {meas_cond}
            GROUP BY r.model
            ORDER BY tokens DESC, requests DESC
            """,
            (day,),
        ).fetchall()

        projects = con.execute(
            f"""
            SELECT r.project_id, COALESCE(p.alias, p.label, r.project_id) AS name,
                   SUM(r.model_requests) AS requests,
                   SUM(r.input_tokens + r.output_tokens + r.cache_read_tokens) AS tokens,
                   SUM(r.estimated_usd) AS estimated_usd
            FROM daily_rollups r
            LEFT JOIN projects p ON p.project_id = r.project_id
            WHERE r.day_local = ? AND r.project_id != '' {meas_cond}
            GROUP BY r.project_id
            ORDER BY tokens DESC, requests DESC
            """,
            (day,),
        ).fetchall()

        hours = con.execute(
            f"""
            SELECT r.hour_local AS hour, SUM(r.model_requests) AS requests,
                   SUM(r.input_tokens + r.output_tokens + r.cache_read_tokens) AS tokens,
                   SUM(r.estimated_usd) AS estimated_usd
            FROM hourly_rollups r
            WHERE r.day_local = ? {meas_cond}
            GROUP BY r.hour_local
            ORDER BY r.hour_local ASC
            """,
            (day,),
        ).fetchall()

        sessions = con.execute(
            f"""
            SELECT s.session_id, s.agent_id, s.primary_model,
                   COALESCE(p.alias, p.label, s.project_id) AS project_name,
                   s.started_at, s.duration_ms, s.model_requests, s.tool_calls,
                   s.input_tokens, s.output_tokens, s.cache_read_tokens, s.estimated_usd
            FROM sessions s
            LEFT JOIN projects p ON p.project_id = s.project_id
            WHERE substr(s.started_at, 1, 10) = ? {"" if include_simulated else "AND s.measurement != 'simulated'"}
            ORDER BY COALESCE(s.estimated_usd, 0) DESC, s.model_requests DESC
            LIMIT 30
            """,
            (day,),
        ).fetchall()

    peak_hour = max(hours, key=lambda h: int(h["tokens"] or 0) + int(h["requests"] or 0), default=None)
    total_tokens = sum(int(a["tokens"] or 0) for a in agents) + summary_only_tokens
    total_usd = round(sum(float(a["estimated_usd"] or 0.0) for a in agents), 4)
    total_reqs = sum(int(a["requests"] or 0) for a in agents)
    total_priced = sum(int(a["priced_requests"] or 0) for a in agents)

    return {
        "day": day,
        "summary": {
            "tokens": total_tokens,
            "summaryOnlyTokens": summary_only_tokens,
            "requests": total_reqs,
            "pricedRequests": total_priced,
            "estimatedUsd": total_usd if total_priced > 0 else None,
            "peakHour": int(peak_hour["hour"]) if peak_hour else None,
        },
        "agents": [
            {
                "agentId": a["agent_id"],
                "requests": int(a["requests"] or 0),
                "toolCalls": int(a["tool_calls"] or 0),
                "tokens": int(a["tokens"] or 0) + summary_by_agent.get(a["agent_id"], 0),
                "summaryOnlyTokens": summary_by_agent.get(a["agent_id"], 0),
                "estimatedUsd": round(float(a["estimated_usd"] or 0.0), 4) if int(a["priced_requests"] or 0) > 0 else None,
            }
            for a in agents
        ],
        "models": [
            {
                "model": m["model"],
                "provider": PricingRegistry.classify_provider(m["model"]),
                "requests": int(m["requests"] or 0),
                "tokens": int(m["tokens"] or 0),
                "estimatedUsd": round(float(m["estimated_usd"] or 0.0), 4) if int(m["priced_requests"] or 0) > 0 else None,
            }
            for m in models
        ],
        "projects": [
            {
                "projectId": pr["project_id"],
                "name": pr["name"],
                "requests": int(pr["requests"] or 0),
                "tokens": int(pr["tokens"] or 0),
                "estimatedUsd": round(float(pr["estimated_usd"] or 0.0), 4),
            }
            for pr in projects
        ],
        "hours": [
            {
                "hour": int(h["hour"]),
                "requests": int(h["requests"] or 0),
                "tokens": int(h["tokens"] or 0),
                "estimatedUsd": round(float(h["estimated_usd"] or 0.0), 4),
            }
            for h in hours
        ],
        "sessions": [
            {
                "sessionId": s["session_id"],
                "agentId": s["agent_id"],
                "primaryModel": s["primary_model"],
                "projectName": s["project_name"],
                "startedAt": s["started_at"],
                "durationMs": s["duration_ms"],
                "modelRequests": int(s["model_requests"] or 0),
                "toolCalls": int(s["tool_calls"] or 0),
                "tokens": (
                    int(s["input_tokens"] or 0)
                    + int(s["output_tokens"] or 0)
                    + int(s["cache_read_tokens"] or 0)
                ) if s["input_tokens"] is not None else None,
                "estimatedUsd": round(float(s["estimated_usd"]), 4) if s["estimated_usd"] is not None else None,
            }
            for s in sessions
        ],
    }


def list_live_events(
    store: SQLiteStore,
    agent_id: Optional[str] = None,
    event_type: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 100,
    include_simulated: bool = False,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if not include_simulated:
        clauses.append("e.measurement != 'simulated'")
    if agent_id:
        clauses.append("e.agent_id = ?")
        params.append(agent_id)
    if event_type:
        clauses.append("e.event_type = ?")
        params.append(event_type)
    if search:
        clauses.append("(e.model LIKE ? OR e.session_id LIKE ? OR e.event_type LIKE ?)")
        like = f"%{search}%"
        params.extend([like, like, like])
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    lim = max(1, min(250, limit))
    params.append(lim)

    with store.connect() as con:
        rows = con.execute(
            f"""
            SELECT
                e.id, e.agent_id, e.provider, e.model, e.session_id,
                COALESCE(p.alias, p.label, e.project_id) AS project_name,
                e.timestamp, e.duration_ms, e.event_type,
                e.input_tokens, e.output_tokens, e.cache_read_tokens, e.reasoning_tokens,
                e.estimated_usd, e.pricing_confidence, e.measurement, e.status
            FROM events e
            LEFT JOIN projects p ON p.project_id = e.project_id
            {where}
            ORDER BY e.timestamp DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        last_scan = con.execute(
            "SELECT run_id, status, mode, started_at, finished_at FROM scan_runs ORDER BY rowid DESC LIMIT 1"
        ).fetchone()

    now = dt.datetime.now(dt.timezone.utc)
    items = []
    for r in rows:
        is_recent = False
        try:
            ts = dt.datetime.fromisoformat(str(r["timestamp"]).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=dt.timezone.utc)
            is_recent = (now - ts).total_seconds() < 3600
        except ValueError:
            pass
        items.append({
            "id": r["id"],
            "agentId": r["agent_id"],
            "provider": r["provider"],
            "model": r["model"],
            "sessionId": r["session_id"],
            "projectName": r["project_name"],
            "timestamp": r["timestamp"],
            "durationMs": r["duration_ms"],
            "eventType": r["event_type"],
            "inputTokens": r["input_tokens"],
            "outputTokens": r["output_tokens"],
            "cacheReadTokens": r["cache_read_tokens"],
            "reasoningTokens": r["reasoning_tokens"],
            "estimatedUsd": round(float(r["estimated_usd"]), 6) if r["estimated_usd"] is not None else None,
            "pricingConfidence": r["pricing_confidence"],
            "measurement": r["measurement"],
            "status": r["status"],
            "freshness": "live" if is_recent else "imported",
        })

    return {
        "items": items,
        "lastScan": dict(last_scan) if last_scan else None,
    }


SETUP_GUIDES: dict[str, str] = {
    "claude_code": "Runs automatically from ~/.claude/projects/**/*.jsonl once Claude Code creates session transcripts.",
    "codex": "Reads cumulative token_count deltas from ~/.codex/sessions and ~/.codex/archived_sessions (read-only).",
    "gemini_cli": "Reads ~/.gemini/tmp/**/chats/session-*.json with reasoning thoughts tracked separately from output.",
    "cursor": "Reads local Cursor state metadata in read-only mode; Cursor does not store exact API token counts locally.",
    "ollama": "Detects local ~/.ollama models; API cost is $0.00. Configure hardware power/throughput in Local vs Cloud.",
    "openai_compat": "Place normalized JSONL usage logs inside ~/.agentscope/custom-logs/ to import gateway or self-hosted telemetry.",
}


def get_data_sources(store: SQLiteStore, ctx: Optional[DiscoveryContext] = None) -> dict[str, Any]:
    c = ctx or DiscoveryContext()
    adapters = build_adapters()
    installations = {i["agentId"]: i for i in store.list_installations()}

    with store.connect() as con:
        stats_rows = con.execute(
            """
            SELECT
                agent_id,
                COUNT(*) AS events,
                COUNT(DISTINCT session_id) AS sessions,
                MIN(day_local) AS first_day,
                MAX(day_local) AS last_day,
                SUM(CASE WHEN input_tokens IS NOT NULL THEN 1 ELSE 0 END) AS with_tokens,
                SUM(CASE WHEN model IS NOT NULL AND model != '' THEN 1 ELSE 0 END) AS with_model,
                SUM(CASE WHEN event_type = 'model_request' AND input_tokens IS NOT NULL THEN 1 ELSE 0 END) AS tokenized_reqs,
                SUM(CASE WHEN event_type = 'model_request' AND input_tokens IS NOT NULL AND estimated_usd IS NOT NULL THEN 1 ELSE 0 END) AS priced_reqs
            FROM events
            WHERE measurement != 'simulated'
            GROUP BY agent_id
            """
        ).fetchall()
        stats_map = {r["agent_id"]: dict(r) for r in stats_rows}
        last_scans = con.execute(
            "SELECT * FROM scan_runs ORDER BY rowid DESC LIMIT 10"
        ).fetchall()

    items = []
    for ad in adapters:
        inst = installations.get(ad.id)
        detected_list = ad.discover(c)
        detected = bool(inst) or bool(detected_list)
        st = stats_map.get(ad.id) or {}
        events_cnt = int(st.get("events") or 0)
        sessions_cnt = int(st.get("sessions") or 0)
        tok_reqs = int(st.get("tokenized_reqs") or 0)
        priced_reqs = int(st.get("priced_reqs") or 0)
        enabled = bool(inst.get("enabled", True)) if inst else True

        dummy_inst = detected_list[0] if detected_list else None
        if dummy_inst:
            caps = ad.capabilities(dummy_inst).model_dump(by_alias=True)
        elif inst:
            caps = inst.get("capabilities") or {}
        else:
            from scanner.schemas import AgentInstallation
            caps = ad.capabilities(
                AgentInstallation(id=f"{ad.id}:probe", agentId=ad.id, name=ad.name, rootPath="", platform=c.os_name)
            ).model_dump(by_alias=True)

        if not enabled:
            state = "disabled"
        elif events_cnt > 0 and tok_reqs > 0:
            state = "detected_collecting"
        elif events_cnt > 0:
            state = "detected_metadata_only"
        elif detected:
            state = "detected_empty"
        elif caps.get("inputTokens") == "experimental" or caps.get("sessionHistory") == "experimental":
            state = "experimental"
        else:
            state = "not_installed"

        items.append({
            "agentId": ad.id,
            "name": ad.name,
            "version": ad.version,
            "state": state,
            "enabled": enabled,
            "detected": detected,
            "rootPath": (inst or {}).get("rootPath") or (detected_list[0].root_path if detected_list else None),
            "lastScannedAt": (inst or {}).get("updatedAt"),
            "sessions": sessions_cnt,
            "events": events_cnt,
            "firstDay": st.get("first_day"),
            "lastDay": st.get("last_day"),
            "hasTokenFields": int(st.get("with_tokens") or 0) > 0,
            "hasModelIds": int(st.get("with_model") or 0) > 0,
            "tokenizedRequests": tok_reqs,
            "pricedRequests": priced_reqs,
            "pricingCoverage": round(priced_reqs / tok_reqs, 4) if tok_reqs > 0 else None,
            "capabilities": caps,
            "setupGuide": SETUP_GUIDES.get(ad.id, f"Place supported logs in the documented {ad.name} directory or add a custom folder in Settings."),
        })

    state_order = {
        "detected_collecting": 0,
        "detected_metadata_only": 1,
        "detected_empty": 2,
        "disabled": 3,
        "experimental": 4,
        "not_installed": 5,
    }
    items.sort(key=lambda x: (state_order.get(x["state"], 9), -x["events"], x["name"]))

    scan_history = []
    for s in last_scans:
        d = dict(s)
        try:
            diags = json.loads(d.get("diagnostics_json") or "[]")
        except Exception:
            diags = []
        scan_history.append({
            "runId": d["run_id"],
            "status": d["status"],
            "mode": d.get("mode", "incremental"),
            "agentsDiscovered": int(d.get("agents_discovered") or 0),
            "filesExamined": int(d.get("files_examined") or 0),
            "filesRead": int(d.get("files_read") or d.get("files_examined") or 0),
            "sessionsTouched": int(d.get("sessions_imported") or 0),
            "eventsProcessed": int(d.get("events_processed") or 0),
            "eventsInserted": int(d.get("events_inserted") or 0),
            "duplicatesSkipped": int(d.get("duplicates_skipped") or 0),
            "unsupportedRecords": int(d.get("unsupported_records") or 0),
            "elapsedMs": int(d.get("elapsed_ms") or 0),
            "diagnostics": diags,
            "startedAt": d.get("started_at"),
            "finishedAt": d.get("finished_at"),
            "error": d.get("error"),
        })

    return {
        "sources": items,
        "summary": {
            "totalAdapters": len(items),
            "installed": sum(1 for x in items if x["detected"]),
            "collectingTokens": sum(1 for x in items if x["state"] == "detected_collecting"),
            "metadataOnly": sum(1 for x in items if x["state"] == "detected_metadata_only"),
            "needsData": sum(1 for x in items if x["state"] == "detected_empty"),
        },
        "scanHistory": scan_history,
    }


def get_cost_waterfall(
    store: SQLiteStore,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_simulated: bool = False,
) -> dict[str, Any]:
    clauses: list[str] = ["e.event_type = 'model_request'"]
    params: list[Any] = []
    if not include_simulated:
        clauses.append("e.measurement != 'simulated'")
    if date_from:
        clauses.append("e.day_local >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("e.day_local <= ?")
        params.append(date_to)
    where = "WHERE " + " AND ".join(clauses)

    uncached_usd = cache_read_usd = cache_write_usd = output_usd = other_usd = 0.0
    total_tokens = priced_tokens = tokenized_reqs = priced_reqs = 0

    with store.connect() as con:
        rows = con.execute(
            f"""
            SELECT e.input_tokens, e.output_tokens, e.cache_read_tokens, e.cache_write_tokens,
                   e.estimated_usd, e.metadata_json
            FROM events e
            {where} AND e.input_tokens IS NOT NULL
            LIMIT 50000
            """,
            params,
        ).fetchall()

    for r in rows:
        tokenized_reqs += 1
        tok_sum = int(r["input_tokens"] or 0) + int(r["output_tokens"] or 0) + int(r["cache_read_tokens"] or 0) + int(r["cache_write_tokens"] or 0)
        total_tokens += tok_sum
        if r["estimated_usd"] is not None:
            priced_reqs += 1
            priced_tokens += tok_sum
            try:
                cc = json.loads(r["metadata_json"] or "{}").get("costCalculation") or {}
            except Exception:
                cc = {}
            u = float(cc.get("inputCostUsd") or 0.0)
            cr = float(cc.get("cacheReadCostUsd") or 0.0)
            cw = float(cc.get("cacheWriteCostUsd") or 0.0)
            out = float(cc.get("outputCostUsd") or 0.0)
            known = u + cr + cw + out
            diff = max(0.0, float(r["estimated_usd"]) - known)
            uncached_usd += u
            cache_read_usd += cr
            cache_write_usd += cw
            output_usd += out
            other_usd += diff

    return {
        "categories": [
            {"key": "uncachedInput", "label": "Uncached Input", "usd": round(uncached_usd, 4)},
            {"key": "cacheRead", "label": "Cached Input Read", "usd": round(cache_read_usd, 4)},
            {"key": "cacheWrite", "label": "Cache Creation", "usd": round(cache_write_usd, 4)},
            {"key": "output", "label": "Output Generation", "usd": round(output_usd, 4)},
            {"key": "other", "label": "Other / Surcharges", "usd": round(other_usd, 4)},
        ],
        "coverage": {
            "tokenizedRequests": tokenized_reqs,
            "pricedRequests": priced_reqs,
            "requestCoverageShare": round(priced_reqs / tokenized_reqs, 4) if tokenized_reqs > 0 else None,
            "totalTokens": total_tokens,
            "pricedTokens": priced_tokens,
            "tokenCoverageShare": round(priced_tokens / total_tokens, 4) if total_tokens > 0 else None,
        },
        "totalEstimatedUsd": round(uncached_usd + cache_read_usd + cache_write_usd + output_usd + other_usd, 4) if priced_reqs > 0 else None,
    }


def get_wrapped_recap(
    store: SQLiteStore,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_simulated: bool = False,
) -> dict[str, Any]:
    ov = get_overview(store, date_from=date_from, date_to=date_to, include_simulated=include_simulated)
    cal = get_activity_calendar(store, date_from=date_from, date_to=date_to, include_simulated=include_simulated)
    t = ov["totals"]
    top_agent = ov["agents"][0] if ov["agents"] else None
    top_model = max(
        ov["models"],
        key=lambda m: (m["inputTokens"] + m["outputTokens"] + m["cacheReadTokens"], m["requests"]),
        default=None,
    )
    busiest_day = max(
        ov["daily"],
        key=lambda d: (
            d["inputTokens"] + d["outputTokens"] + d["cacheReadTokens"]
            + d["cacheWriteTokens"] + d["summaryOnlyTokens"],
            d["requests"],
        ),
        default=None,
    )
    top_project = ov["topProjects"][0] if ov["topProjects"] else None
    largest_session = ov["topSessions"][0] if ov["topSessions"] else None
    total_tokens = t["totalTokens"] or 0

    return {
        "period": {"dateFrom": date_from, "dateTo": date_to},
        "totalTokens": total_tokens,
        "summaryOnlyTokens": t["summaryOnlyTokens"],
        "summaryOnlySessions": t["summaryOnlySessions"],
        "inputTokens": t["inputTokens"],
        "outputTokens": t["outputTokens"],
        "cacheReadTokens": t["cacheReadTokens"],
        "cacheHitShare": t["cacheHitShare"],
        "sessions": t["sessions"],
        "activeDays": t["activeDays"],
        "longestStreak": t["longestStreak"],
        "estimatedUsd": t["estimatedUsd"],
        "topAgent": top_agent,
        "topModel": top_model,
        "busiestDay": (
            {
                "day": busiest_day["day"],
                "tokens": busiest_day["inputTokens"] + busiest_day["outputTokens"]
                + busiest_day["cacheReadTokens"] + busiest_day["cacheWriteTokens"]
                + busiest_day["summaryOnlyTokens"],
                "requests": busiest_day["requests"],
            }
            if busiest_day
            else None
        ),
        "topProject": {**top_project, "name": "Top Project (anonymized)"} if top_project else None,
        "largestSession": largest_session,
        "monthlyCalendar": cal["days"][-90:],
        "privacyNote": "Project paths, usernames, and raw prompts are hidden by default.",
    }


# --- Research Notebooks & Saved Scenarios ---

def list_notebooks(store: SQLiteStore) -> list[dict[str, Any]]:
    with store.connect() as con:
        rows = con.execute("SELECT * FROM research_notebooks ORDER BY updated_at DESC").fetchall()
    return [
        {
            "id": r["id"],
            "title": r["title"],
            "description": r["description"],
            "datasetVersion": r["dataset_version"],
            "pricingVersion": r["pricing_version"],
            "filters": json.loads(r["filters_json"] or "{}"),
            "cells": json.loads(r["cells_json"] or "[]"),
            "assumptions": json.loads(r["assumptions_json"] or "[]"),
            "missingDataSummary": r["missing_data_summary"],
            "createdAt": r["created_at"],
            "updatedAt": r["updated_at"],
        }
        for r in rows
    ]


def save_notebook(store: SQLiteStore, payload: dict[str, Any]) -> dict[str, Any]:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    nid = str(payload.get("id") or f"nb_{uuid.uuid4().hex[:8]}")
    pricing_ver = str(payload.get("pricingVersion") or PricingRegistry.load().version)
    with store.connect() as con:
        existing = con.execute("SELECT created_at FROM research_notebooks WHERE id = ?", (nid,)).fetchone()
        created = existing["created_at"] if existing else now
        con.execute(
            """
            INSERT INTO research_notebooks(
                id, title, description, dataset_version, pricing_version,
                filters_json, cells_json, assumptions_json, missing_data_summary,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                description = excluded.description,
                dataset_version = excluded.dataset_version,
                pricing_version = excluded.pricing_version,
                filters_json = excluded.filters_json,
                cells_json = excluded.cells_json,
                assumptions_json = excluded.assumptions_json,
                missing_data_summary = excluded.missing_data_summary,
                updated_at = excluded.updated_at
            """,
            (
                nid,
                str(payload.get("title") or "Untitled Investigation"),
                str(payload.get("description") or ""),
                str(payload.get("datasetVersion") or "1.0"),
                pricing_ver,
                json.dumps(payload.get("filters") or {}),
                json.dumps(payload.get("cells") or []),
                json.dumps(payload.get("assumptions") or []),
                str(payload.get("missingDataSummary") or ""),
                created,
                now,
            ),
        )
    return {"id": nid, "updatedAt": now}


def delete_notebook(store: SQLiteStore, nid: str) -> None:
    with store.connect() as con:
        con.execute("DELETE FROM research_notebooks WHERE id = ?", (nid,))


def list_scenarios(store: SQLiteStore) -> list[dict[str, Any]]:
    with store.connect() as con:
        rows = con.execute("SELECT * FROM saved_scenarios ORDER BY updated_at DESC").fetchall()
    return [
        {
            "id": r["id"],
            "name": r["name"],
            "description": r["description"],
            "config": json.loads(r["config_json"] or "{}"),
            "result": json.loads(r["result_json"] or "{}"),
            "createdAt": r["created_at"],
            "updatedAt": r["updated_at"],
        }
        for r in rows
    ]


def save_scenario(store: SQLiteStore, payload: dict[str, Any]) -> dict[str, Any]:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    sid = str(payload.get("id") or f"sc_{uuid.uuid4().hex[:8]}")
    with store.connect() as con:
        existing = con.execute("SELECT created_at FROM saved_scenarios WHERE id = ?", (sid,)).fetchone()
        created = existing["created_at"] if existing else now
        con.execute(
            """
            INSERT INTO saved_scenarios(id, name, description, config_json, result_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                description = excluded.description,
                config_json = excluded.config_json,
                result_json = excluded.result_json,
                updated_at = excluded.updated_at
            """,
            (
                sid,
                str(payload.get("name") or "Untitled Scenario"),
                str(payload.get("description") or ""),
                json.dumps(payload.get("config") or {}),
                json.dumps(payload.get("result") or {}),
                created,
                now,
            ),
        )
    return {"id": sid, "updatedAt": now}


def delete_scenario(store: SQLiteStore, sid: str) -> None:
    with store.connect() as con:
        con.execute("DELETE FROM saved_scenarios WHERE id = ?", (sid,))

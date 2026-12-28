"""Core analytical queries over SQLite WAL store with null-safe semantics."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
import time
from typing import Any, Optional

from scanner.pricing import PricingRegistry
from scanner.storage.sqlite_store import SQLiteStore

_OVERVIEW_CACHE: dict[tuple, tuple[float, dict[str, Any]]] = {}
_OVERVIEW_CACHE_TTL_SEC = 30.0
_OVERVIEW_CACHE_MAX = 64
_SUMMARY_ONLY_TOKEN_SQL = (
    "CASE WHEN json_valid(e.metadata_json) "
    "THEN COALESCE(CAST(json_extract(e.metadata_json, '$.totalTokensSummaryOnly') AS INTEGER), 0) "
    "ELSE 0 END"
)


def invalidate_query_cache() -> None:
    _OVERVIEW_CACHE.clear()


def _filter_clauses(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    agent_id: Optional[str] = None,
    model: Optional[str] = None,
    project_id: Optional[str] = None,
    include_simulated: bool = False,
    table_alias: str = "e",
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    p = f"{table_alias}." if table_alias else ""
    if not include_simulated:
        clauses.append(f"{p}measurement != 'simulated'")
    if date_from:
        clauses.append(f"{p}day_local >= ?")
        params.append(date_from)
    if date_to:
        clauses.append(f"{p}day_local <= ?")
        params.append(date_to)
    if agent_id:
        clauses.append(f"{p}agent_id = ?")
        params.append(agent_id)
    if model:
        clauses.append(f"{p}model = ?")
        params.append(model)
    if project_id:
        clauses.append(f"{p}project_id = ?")
        params.append(project_id)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    return where, params


def _longest_streak(days: list[str]) -> int:
    if not days:
        return 0
    parsed = sorted({dt.date.fromisoformat(d) for d in days if len(d) == 10})
    if not parsed:
        return 0
    best = cur = 1
    for i in range(1, len(parsed)):
        if (parsed[i] - parsed[i - 1]).days == 1:
            cur += 1
            best = max(best, cur)
        else:
            cur = 1
    return best


def _rollup_clauses(
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    agent_id: Optional[str] = None,
    model: Optional[str] = None,
    project_id: Optional[str] = None,
    include_simulated: bool = False,
) -> tuple[str, list[Any]]:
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
    return where, params


def _has_non_null(con: Any, where: str, params: list[Any], col: str, extra: str = "") -> bool:
    join_kw = "AND" if where else "WHERE"
    row = con.execute(
        f"SELECT 1 FROM events e {where} {join_kw} e.{col} IS NOT NULL {extra} LIMIT 1",
        params,
    ).fetchone()
    return row is not None


def _compute_previous_period(
    store: SQLiteStore,
    *,
    date_from: Optional[str],
    date_to: Optional[str],
    agent_id: Optional[str],
    model: Optional[str],
    project_id: Optional[str],
    include_simulated: bool,
) -> Optional[dict[str, Any]]:
    if not date_from or not date_to:
        return None
    try:
        d1 = dt.date.fromisoformat(date_from)
        d2 = dt.date.fromisoformat(date_to)
    except ValueError:
        return None
    span = max(1, (d2 - d1).days + 1)
    prev_to = (d1 - dt.timedelta(days=1)).isoformat()
    prev_from = (d1 - dt.timedelta(days=span)).isoformat()
    r_where, r_params = _rollup_clauses(prev_from, prev_to, agent_id, model, project_id, include_simulated)
    with store.connect() as con:
        row = con.execute(
            f"""
            SELECT
                SUM(r.model_requests) AS model_requests,
                SUM(r.input_tokens) AS input_tokens,
                SUM(r.output_tokens) AS output_tokens,
                SUM(r.cache_read_tokens) AS cache_read_tokens,
                SUM(r.estimated_usd) AS estimated_usd,
                SUM(r.estimated_non_null) AS est_nn,
                SUM(r.input_non_null) AS in_nn
            FROM daily_rollups r
            {r_where}
            """,
            r_params,
        ).fetchone()
    if not row or not row["model_requests"]:
        return {"dateFrom": prev_from, "dateTo": prev_to, "modelRequests": 0, "totalTokens": 0, "estimatedUsd": None}
    has_tok = int(row["in_nn"] or 0) > 0
    has_est = int(row["est_nn"] or 0) > 0
    tot_tok = (int(row["input_tokens"] or 0) + int(row["output_tokens"] or 0) + int(row["cache_read_tokens"] or 0)) if has_tok else None
    return {
        "dateFrom": prev_from,
        "dateTo": prev_to,
        "modelRequests": int(row["model_requests"] or 0),
        "totalTokens": tot_tok,
        "estimatedUsd": round(float(row["estimated_usd"] or 0.0), 4) if has_est else None,
    }


def get_budget_status(store: SQLiteStore) -> dict[str, Any]:
    cfg = store.get_setting(
        "budgets",
        {"monthlyApiEquivLimitUsd": None, "monthlyActualSpendLimitUsd": None, "alertsEnabled": True},
    )
    month_start = dt.date.today().replace(day=1).isoformat()
    with store.connect() as con:
        row = con.execute(
            """
            SELECT
                SUM(COALESCE(estimated_usd, 0.0)) AS est_usd,
                SUM(COALESCE(actual_usd, 0.0)) AS act_usd
            FROM daily_rollups
            WHERE day_local >= ? AND measurement != 'simulated'
            """,
            (month_start,),
        ).fetchone()
        sub_row = con.execute(
            "SELECT SUM(monthly_usd * COALESCE(fx_rate_to_usd, 1.0) * (1.0 + COALESCE(tax_rate_pct, 0.0)/100.0)) AS s FROM subscriptions"
        ).fetchone()
    month_api = round(float(row["est_usd"] or 0.0), 4) if row else 0.0
    month_actual = round(float(row["act_usd"] or 0.0) + float(sub_row["s"] or 0.0), 4) if row else 0.0
    api_lim = cfg.get("monthlyApiEquivLimitUsd")
    act_lim = cfg.get("monthlyActualSpendLimitUsd")
    return {
        "monthStart": month_start,
        "monthlyApiEquivLimitUsd": api_lim,
        "monthlyActualSpendLimitUsd": act_lim,
        "alertsEnabled": bool(cfg.get("alertsEnabled", True)),
        "currentMonthApiEquivUsd": month_api,
        "currentMonthActualSpendUsd": month_actual,
        "apiEquivUtilization": round(month_api / api_lim, 4) if api_lim and api_lim > 0 else None,
        "actualSpendUtilization": round(month_actual / act_lim, 4) if act_lim and act_lim > 0 else None,
    }


def get_overview(
    store: SQLiteStore,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    agent_id: Optional[str] = None,
    model: Optional[str] = None,
    project_id: Optional[str] = None,
    include_simulated: bool = False,
) -> dict[str, Any]:
    cache_key = (
        str(store.db_path),
        getattr(store, "cache_epoch", 0),
        date_from,
        date_to,
        agent_id,
        model,
        project_id,
        bool(include_simulated),
    )
    now_ts = time.monotonic()
    cached = _OVERVIEW_CACHE.get(cache_key)
    if cached and (now_ts - cached[0]) < _OVERVIEW_CACHE_TTL_SEC:
        return cached[1]

    r_where, r_params = _rollup_clauses(date_from, date_to, agent_id, model, project_id, include_simulated)

    with store.connect() as con:
        totals_row = con.execute(
            f"""
            SELECT
                SUM(r.event_count) AS total_events,
                COUNT(DISTINCT CASE WHEN r.project_id != '' THEN r.project_id END) AS projects_count,
                COUNT(DISTINCT CASE WHEN r.model != '' THEN r.model END) AS models_count,
                SUM(r.model_requests) AS model_requests,
                SUM(r.tool_calls) AS tool_calls,
                SUM(r.errors) AS errors,
                SUM(r.retries) AS retries,
                SUM(r.input_tokens) AS input_tokens,
                SUM(r.output_tokens) AS output_tokens,
                SUM(r.cache_read_tokens) AS cache_read_tokens,
                SUM(r.cache_write_tokens) AS cache_write_tokens,
                SUM(r.reasoning_tokens) AS reasoning_tokens,
                SUM(r.actual_usd) AS actual_usd,
                SUM(r.estimated_usd) AS estimated_usd,
                SUM(r.priced_requests) AS priced_cnt,
                SUM(CASE WHEN r.input_non_null > 0 THEN r.model_requests ELSE 0 END) AS tok_reqs,
                SUM(r.input_non_null) AS in_nn,
                SUM(r.output_non_null) AS out_nn,
                SUM(r.cache_read_non_null) AS cr_nn,
                SUM(r.cache_write_non_null) AS cw_nn,
                SUM(r.reasoning_non_null) AS rs_nn,
                SUM(r.actual_non_null) AS act_nn,
                SUM(r.estimated_non_null) AS est_nn
            FROM daily_rollups r
            {r_where}
            """,
            r_params,
        ).fetchone()

        s_clauses: list[str] = []
        s_params: list[Any] = []
        if not include_simulated:
            s_clauses.append("s.measurement != 'simulated'")
        if agent_id:
            s_clauses.append("s.agent_id = ?")
            s_params.append(agent_id)
        if project_id:
            s_clauses.append("s.project_id = ?")
            s_params.append(project_id)
        if model:
            s_clauses.append("s.primary_model = ?")
            s_params.append(model)
        if date_from:
            s_clauses.append("s.started_at >= ?")
            s_params.append(date_from)
        if date_to:
            s_clauses.append("s.started_at <= ?")
            s_params.append(f"{date_to}T23:59:59.999999+00:00")
        s_where = "WHERE " + " AND ".join(s_clauses) if s_clauses else ""
        sess_agg = con.execute(
            f"""
            SELECT COUNT(*) AS cnt,
                   SUM(COALESCE(s.duration_ms, 0)) AS active_ms,
                   SUM(CASE WHEN s.input_tokens IS NULL AND s.output_tokens IS NULL
                                 AND s.cache_read_tokens IS NULL AND s.cache_write_tokens IS NULL
                            THEN 1 ELSE 0 END) AS sessions_without_token_breakdown
            FROM sessions s {s_where}
            """,
            s_params,
        ).fetchone()
        sess_by_agent_rows = con.execute(
            f"SELECT s.agent_id, COUNT(*) AS sessions FROM sessions s {s_where} GROUP BY s.agent_id",
            s_params,
        ).fetchall()
        sess_by_agent = {r["agent_id"]: int(r["sessions"]) for r in sess_by_agent_rows}
        sessions_count = int(sess_agg["cnt"] or 0)
        active_ms = int(sess_agg["active_ms"] or 0)

        event_where, event_params = _filter_clauses(
            date_from, date_to, agent_id, model, project_id, include_simulated, "e"
        )
        summary_rows = con.execute(
            f"""
            SELECT e.agent_id,
                   SUM({_SUMMARY_ONLY_TOKEN_SQL}) AS summary_only_tokens,
                   SUM(CASE WHEN ({_SUMMARY_ONLY_TOKEN_SQL}) > 0 THEN 1 ELSE 0 END) AS summary_only_sessions
            FROM events e
            {event_where}
            GROUP BY e.agent_id
            """,
            event_params,
        ).fetchall()
        summary_by_agent = {
            r["agent_id"]: {
                "tokens": int(r["summary_only_tokens"] or 0),
                "sessions": int(r["summary_only_sessions"] or 0),
            }
            for r in summary_rows
        }
        summary_by_day_rows = con.execute(
            f"""
            SELECT e.day_local AS day, SUM({_SUMMARY_ONLY_TOKEN_SQL}) AS tokens
            FROM events e
            {event_where}
            GROUP BY e.day_local
            """,
            event_params,
        ).fetchall()
        summary_by_day = {r["day"]: int(r["tokens"] or 0) for r in summary_by_day_rows}

        daily_rows = con.execute(
            f"""
            SELECT
                r.day_local AS day,
                0 AS sessions,
                SUM(r.model_requests) AS requests,
                SUM(r.tool_calls) AS tool_calls,
                SUM(r.input_tokens) AS input_tokens,
                SUM(r.output_tokens) AS output_tokens,
                SUM(r.cache_read_tokens) AS cache_read_tokens,
                SUM(r.cache_write_tokens) AS cache_write_tokens,
                SUM(r.estimated_usd) AS estimated_usd,
                SUM(r.actual_usd) AS actual_usd
            FROM daily_rollups r
            {r_where}
            GROUP BY r.day_local
            ORDER BY r.day_local ASC
            """,
            r_params,
        ).fetchall()

        agent_rows = con.execute(
            f"""
            SELECT
                r.agent_id AS agent_id,
                COUNT(DISTINCT r.day_local) AS active_days,
                SUM(r.model_requests) AS model_requests,
                SUM(r.tool_calls) AS tool_calls,
                SUM(r.errors) AS errors,
                SUM(r.input_tokens) AS input_tokens,
                SUM(r.output_tokens) AS output_tokens,
                SUM(r.cache_read_tokens) AS cache_read_tokens,
                SUM(r.cache_write_tokens) AS cache_write_tokens,
                SUM(r.estimated_usd) AS estimated_usd,
                SUM(r.actual_usd) AS actual_usd,
                SUM(r.input_non_null) AS in_nn,
                SUM(r.estimated_non_null) AS est_nn,
                SUM(r.actual_non_null) AS act_nn
            FROM daily_rollups r
            {r_where}
            GROUP BY r.agent_id
            ORDER BY estimated_usd DESC, model_requests DESC
            """,
            r_params,
        ).fetchall()

        model_rows = con.execute(
            f"""
            SELECT
                r.model AS model,
                SUM(r.model_requests) AS requests,
                SUM(r.priced_requests) AS priced_requests,
                SUM(r.input_tokens) AS input_tokens,
                SUM(r.output_tokens) AS output_tokens,
                SUM(r.cache_read_tokens) AS cache_read_tokens,
                SUM(r.cache_write_tokens) AS cache_write_tokens,
                SUM(r.estimated_usd) AS estimated_usd
            FROM daily_rollups r
            {r_where} {"AND" if r_where else "WHERE"} r.model != '' AND r.model_requests > 0
            GROUP BY r.model
            ORDER BY estimated_usd DESC, requests DESC
            LIMIT 20
            """,
            r_params,
        ).fetchall()

        tool_rows = con.execute(
            f"""
            SELECT t.tool_category AS cat, SUM(t.count) AS cnt
            FROM tool_category_rollups t
            {r_where.replace("r.", "t.")}
            GROUP BY t.tool_category
            ORDER BY cnt DESC
            """,
            r_params,
        ).fetchall()

        hourly_rows = con.execute(
            f"""
            SELECT h.hour_local AS hour, SUM(h.model_requests) AS requests, SUM(h.estimated_usd) AS estimated_usd,
                   SUM(h.input_tokens + h.output_tokens + h.cache_read_tokens) AS tokens
            FROM hourly_rollups h
            {r_where.replace("r.", "h.")}
            GROUP BY h.hour_local
            ORDER BY h.hour_local ASC
            """,
            r_params,
        ).fetchall()

        proj_rows = con.execute(
            f"""
            SELECT
                r.project_id AS project_id,
                COALESCE(p.alias, p.label, r.project_id) AS name,
                SUM(r.model_requests) AS requests,
                SUM(r.input_tokens + r.output_tokens + r.cache_read_tokens) AS tokens,
                SUM(r.estimated_usd) AS estimated_usd
            FROM daily_rollups r
            LEFT JOIN projects p ON p.project_id = r.project_id
            {r_where} {"AND" if r_where else "WHERE"} r.project_id != ''
            GROUP BY r.project_id
            ORDER BY estimated_usd DESC, tokens DESC
            LIMIT 10
            """,
            r_params,
        ).fetchall()

        top_sess_rows = con.execute(
            f"""
            SELECT s.session_id, s.agent_id, s.primary_model, COALESCE(p.alias, p.label, s.project_id) AS project_name,
                   s.duration_ms, s.model_requests, s.estimated_usd
            FROM sessions s
            LEFT JOIN projects p ON p.project_id = s.project_id
            WHERE {"1=1" if include_simulated else "s.measurement != 'simulated'"}
              {"AND s.agent_id = ?" if agent_id else ""}
              {"AND s.project_id = ?" if project_id else ""}
            ORDER BY COALESCE(s.estimated_usd, 0) DESC, s.started_at DESC
            LIMIT 5
            """,
            [x for x in (agent_id, project_id) if x],
        ).fetchall()

        has_in = int(totals_row["in_nn"] or 0) > 0
        has_out = int(totals_row["out_nn"] or 0) > 0
        has_cr = int(totals_row["cr_nn"] or 0) > 0
        has_cw = int(totals_row["cw_nn"] or 0) > 0
        has_rs = int(totals_row["rs_nn"] or 0) > 0
        has_act = int(totals_row["act_nn"] or 0) > 0
        has_est = int(totals_row["est_nn"] or 0) > 0

        agent_has_tok = {
            ar["agent_id"]: (
                int(ar["in_nn"] or 0) > 0,
                int(ar["est_nn"] or 0) > 0,
                int(ar["act_nn"] or 0) > 0,
            )
            for ar in agent_rows
        }

        sim_row = con.execute("SELECT 1 FROM daily_rollups WHERE measurement = 'simulated' LIMIT 1").fetchone()

    inp = int(totals_row["input_tokens"] or 0) if has_in else None
    out = int(totals_row["output_tokens"] or 0) if has_out else None
    cr = int(totals_row["cache_read_tokens"] or 0) if has_cr else None
    cw = int(totals_row["cache_write_tokens"] or 0) if has_cw else None
    rs = int(totals_row["reasoning_tokens"] or 0) if has_rs else None
    summary_only_tokens = sum(row["tokens"] for row in summary_by_agent.values())
    summary_only_sessions = sum(row["sessions"] for row in summary_by_agent.values())
    has_breakdown_tokens = any((has_in, has_out, has_cr, has_cw))
    total_tokens = (
        (inp or 0) + (out or 0) + (cr or 0) + (cw or 0) + summary_only_tokens
        if has_breakdown_tokens or summary_only_tokens > 0
        else None
    )
    act = round(float(totals_row["actual_usd"] or 0.0), 4) if has_act else None
    est = round(float(totals_row["estimated_usd"] or 0.0), 4) if has_est else None

    cache_share = None
    if inp is not None and cr is not None:
        denom = inp + cr + (cw or 0)
        cache_share = round(cr / denom, 4) if denom > 0 else None

    days_list = [r["day"] for r in daily_rows]
    req_cnt = int(totals_row["model_requests"] or 0)
    tok_req_cnt = int(totals_row["tok_reqs"] or 0)
    err_cnt = int(totals_row["errors"] or 0)
    retry_cnt = int(totals_row["retries"] or 0)
    priced_cnt = int(totals_row["priced_cnt"] or 0)

    result = {
        "totals": {
            "totalEvents": int(totals_row["total_events"] or 0),
            "sessions": sessions_count,
            "sessionsWithoutTokenBreakdown": int(sess_agg["sessions_without_token_breakdown"] or 0),
            "projects": int(totals_row["projects_count"] or 0),
            "models": int(totals_row["models_count"] or 0),
            "modelRequests": req_cnt,
            "toolCalls": int(totals_row["tool_calls"] or 0),
            "errors": err_cnt,
            "retries": retry_cnt,
            "errorRate": round(err_cnt / max(1, req_cnt), 4) if req_cnt > 0 else None,
            "retryRate": round(retry_cnt / max(1, req_cnt), 4) if req_cnt > 0 else None,
            "activeTimeMs": active_ms,
            "activeDays": len(days_list),
            "longestStreak": _longest_streak(days_list),
            "inputTokens": inp,
            "outputTokens": out,
            "cacheReadTokens": cr,
            "cacheWriteTokens": cw,
            "reasoningTokens": rs,
            "totalTokens": total_tokens,
            "summaryOnlyTokens": summary_only_tokens,
            "summaryOnlySessions": summary_only_sessions,
            "cacheHitShare": cache_share,
            "actualUsd": act,
            "estimatedUsd": est,
        },
        "daily": [
            {
                "day": r["day"],
                "sessions": int(r["sessions"]),
                "requests": int(r["requests"]),
                "toolCalls": int(r["tool_calls"]),
                "inputTokens": int(r["input_tokens"]),
                "outputTokens": int(r["output_tokens"]),
                "cacheReadTokens": int(r["cache_read_tokens"]),
                "cacheWriteTokens": int(r["cache_write_tokens"]),
                "summaryOnlyTokens": summary_by_day.get(r["day"], 0),
                "estimatedUsd": round(float(r["estimated_usd"]), 4),
                "actualUsd": round(float(r["actual_usd"]), 4),
            }
            for r in daily_rows
        ],
        "agents": [
            {
                "agentId": r["agent_id"],
                "sessions": sess_by_agent.get(r["agent_id"], 0),
                "activeDays": int(r["active_days"]),
                "modelRequests": int(r["model_requests"]),
                "toolCalls": int(r["tool_calls"]),
                "errors": int(r["errors"]),
                "inputTokens": int(r["input_tokens"]) if agent_has_tok[r["agent_id"]][0] else None,
                "outputTokens": int(r["output_tokens"]) if agent_has_tok[r["agent_id"]][0] else None,
                "cacheReadTokens": int(r["cache_read_tokens"]) if agent_has_tok[r["agent_id"]][0] else None,
                "cacheWriteTokens": int(r["cache_write_tokens"]) if agent_has_tok[r["agent_id"]][0] else None,
                "summaryOnlyTokens": summary_by_agent.get(r["agent_id"], {}).get("tokens", 0),
                "summaryOnlySessions": summary_by_agent.get(r["agent_id"], {}).get("sessions", 0),
                "estimatedUsd": round(float(r["estimated_usd"]), 4) if agent_has_tok[r["agent_id"]][1] else None,
                "actualUsd": round(float(r["actual_usd"]), 4) if agent_has_tok[r["agent_id"]][2] else None,
            }
            for r in agent_rows
        ],
        "models": [
            {
                "model": r["model"],
                "provider": PricingRegistry.classify_provider(r["model"]),
                "tier": PricingRegistry.classify_tier(r["model"]),
                "requests": int(r["requests"]),
                "pricedRequests": int(r["priced_requests"] or 0),
                "inputTokens": int(r["input_tokens"]),
                "outputTokens": int(r["output_tokens"]),
                "cacheReadTokens": int(r["cache_read_tokens"]),
                "cacheWriteTokens": int(r["cache_write_tokens"]),
                "estimatedUsd": round(float(r["estimated_usd"]), 4),
            }
            for r in model_rows
        ],
        "toolCategories": [{"category": str(r["cat"]), "count": int(r["cnt"])} for r in tool_rows],
        "hourly": [
            {
                "hour": int(r["hour"]),
                "requests": int(r["requests"]),
                "tokens": int(r["tokens"]),
                "estimatedUsd": round(float(r["estimated_usd"]), 4),
            }
            for r in hourly_rows
        ],
        "topProjects": [
            {
                "projectId": r["project_id"],
                "name": r["name"],
                "requests": int(r["requests"]),
                "tokens": int(r["tokens"]),
                "estimatedUsd": round(float(r["estimated_usd"]), 4),
            }
            for r in proj_rows
        ],
        "topSessions": [
            {
                "sessionId": r["session_id"],
                "agentId": r["agent_id"],
                "primaryModel": r["primary_model"],
                "projectName": r["project_name"],
                "durationMs": r["duration_ms"],
                "modelRequests": int(r["model_requests"]),
                "estimatedUsd": round(float(r["estimated_usd"]), 4) if r["estimated_usd"] is not None else None,
            }
            for r in top_sess_rows
        ],
        "pricingCoverage": {
            "totalTokenizedRequests": tok_req_cnt,
            "pricedRequests": priced_cnt,
            "coverageShare": round(priced_cnt / tok_req_cnt, 4) if tok_req_cnt > 0 else None,
        },
        "previousPeriod": _compute_previous_period(
            store,
            date_from=date_from,
            date_to=date_to,
            agent_id=agent_id,
            model=model,
            project_id=project_id,
            include_simulated=include_simulated,
        ),
        "hasSimulatedData": sim_row is not None,
    }
    if len(_OVERVIEW_CACHE) >= _OVERVIEW_CACHE_MAX:
        _OVERVIEW_CACHE.clear()
    _OVERVIEW_CACHE[cache_key] = (now_ts, result)
    return result


def get_agents_comparison(
    store: SQLiteStore,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_simulated: bool = False,
) -> dict[str, Any]:
    overview = get_overview(store, date_from=date_from, date_to=date_to, include_simulated=include_simulated)
    where, params = _filter_clauses(date_from, date_to, None, None, None, include_simulated, "e")

    with store.connect() as con:
        inst_map = {i["agentId"]: i for i in store.list_installations()}
        sess_rows = con.execute(
            f"""
            SELECT
                s.agent_id,
                AVG(s.duration_ms) AS avg_duration_ms,
                AVG(s.tool_calls) AS avg_tool_calls,
                COUNT(DISTINCT s.project_id) AS project_count,
                SUM(s.retries) AS retries
            FROM sessions s
            WHERE s.session_id IN (SELECT DISTINCT e.session_id FROM events e {where})
            GROUP BY s.agent_id
            """,
            params,
        ).fetchall()
        sess_by_agent = {r["agent_id"]: r for r in sess_rows}

    agents = []
    for a in overview["agents"]:
        aid = a["agentId"]
        srow = sess_by_agent.get(aid)
        inp = a["inputTokens"]
        out = a["outputTokens"]
        cr = a["cacheReadTokens"]
        cw = a["cacheWriteTokens"]
        summary_only_tokens = int(a.get("summaryOnlyTokens") or 0)
        has_breakdown_tokens = any(value is not None for value in (inp, out, cr, cw))
        tot_tok = (
            (inp or 0) + (out or 0) + (cr or 0) + (cw or 0) + summary_only_tokens
            if has_breakdown_tokens or summary_only_tokens > 0
            else None
        )
        io_ratio = round(inp / out, 2) if (inp is not None and out and out > 0) else None
        cache_share = None
        if inp is not None and cr is not None:
            denom = inp + cr + (cw or 0)
            cache_share = round(cr / denom, 4) if denom > 0 else None
        sessions = max(1, a["sessions"])
        est_usd = a["estimatedUsd"]
        cost_per_sess = round(est_usd / sessions, 4) if est_usd is not None else None
        inst = inst_map.get(aid, {})
        agents.append({
            "agentId": aid,
            "name": inst.get("name") or aid,
            "capabilities": inst.get("capabilities") or {},
            "sessions": a["sessions"],
            "activeDays": a["activeDays"],
            "totalTokens": tot_tok,
            "summaryOnlyTokens": summary_only_tokens,
            "summaryOnlySessions": int(a.get("summaryOnlySessions") or 0),
            "inputTokens": inp,
            "outputTokens": out,
            "cacheReadTokens": cr,
            "inputOutputRatio": io_ratio,
            "cacheHitShare": cache_share,
            "avgSessionDurationMs": int(srow["avg_duration_ms"]) if (srow and srow["avg_duration_ms"] is not None) else None,
            "toolCallsPerSession": round(float(srow["avg_tool_calls"]), 2) if srow and srow["avg_tool_calls"] is not None else 0.0,
            "errors": a["errors"],
            "retries": int(srow["retries"] or 0) if srow else 0,
            "projectsCount": int(srow["project_count"] or 0) if srow else 0,
            "estimatedUsd": est_usd,
            "costPerSessionUsd": cost_per_sess,
        })

    return {
        "methodologyNote": (
            "Observational telemetry only. Workloads differ across agents, repositories, and tasks; "
            "fewer tokens or lower cost does not imply higher task quality or completion success."
        ),
        "agents": agents,
    }


def list_sessions(
    store: SQLiteStore,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    agent_id: Optional[str] = None,
    model: Optional[str] = None,
    project_id: Optional[str] = None,
    search: Optional[str] = None,
    include_simulated: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    no_ev_filter = date_from is None and date_to is None and model is None
    base_clauses: list[str] = []
    base_params: list[Any] = []
    if no_ev_filter:
        if not include_simulated:
            base_clauses.append("s.measurement != 'simulated'")
        if agent_id:
            base_clauses.append("s.agent_id = ?")
            base_params.append(agent_id)
        if project_id:
            base_clauses.append("s.project_id = ?")
            base_params.append(project_id)
    else:
        where, params = _filter_clauses(date_from, date_to, agent_id, model, project_id, include_simulated, "e")
        base_clauses.append(
            f"EXISTS (SELECT 1 FROM events e {where} {'AND' if where else 'WHERE'} e.session_id = s.session_id)"
        )
        base_params.extend(params)

    if search:
        base_clauses.append(
            "(s.session_id LIKE ? OR s.agent_id LIKE ? OR COALESCE(s.primary_model,'') LIKE ? OR COALESCE(p.alias, p.label, s.project_id, '') LIKE ?)"
        )
        pat = f"%{search}%"
        base_params.extend([pat, pat, pat, pat])

    full_where = "WHERE " + " AND ".join(base_clauses) if base_clauses else ""

    with store.connect() as con:
        rows = con.execute(
            f"""
            SELECT s.*, COALESCE(p.alias, p.label, s.project_id) AS project_name
            FROM sessions s
            LEFT JOIN projects p ON p.project_id = s.project_id
            {full_where}
            ORDER BY COALESCE(s.estimated_usd, 0) DESC, s.started_at DESC
            LIMIT ? OFFSET ?
            """,
            [*base_params, limit, offset],
        ).fetchall()

        total_row = con.execute(
            f"""
            SELECT COUNT(*) AS c
            FROM sessions s
            LEFT JOIN projects p ON p.project_id = s.project_id
            {full_where}
            """,
            base_params,
        ).fetchone()

    items = []
    for r in rows:
        items.append({
            "sessionId": r["session_id"],
            "agentId": r["agent_id"],
            "parentSessionId": r["parent_session_id"],
            "projectId": r["project_id"],
            "projectName": r["project_name"],
            "startedAt": r["started_at"],
            "endedAt": r["ended_at"],
            "durationMs": r["duration_ms"],
            "primaryModel": r["primary_model"],
            "measurement": r["measurement"],
            "eventCount": int(r["event_count"]),
            "modelRequests": int(r["model_requests"]),
            "toolCalls": int(r["tool_calls"]),
            "errors": int(r["errors"]),
            "retries": int(r["retries"]),
            "inputTokens": r["input_tokens"],
            "outputTokens": r["output_tokens"],
            "cacheReadTokens": r["cache_read_tokens"],
            "cacheWriteTokens": r["cache_write_tokens"],
            "reasoningTokens": r["reasoning_tokens"],
            "actualUsd": r["actual_usd"],
            "estimatedUsd": round(r["estimated_usd"], 4) if r["estimated_usd"] is not None else None,
        })
    return {"total": int(total_row["c"] or 0), "items": items}


def get_session_timeline(store: SQLiteStore, session_id: str) -> Optional[dict[str, Any]]:
    with store.connect() as con:
        sess = con.execute(
            """
            SELECT s.*, COALESCE(p.alias, p.label, s.project_id) AS project_name
            FROM sessions s
            LEFT JOIN projects p ON p.project_id = s.project_id
            WHERE s.session_id = ?
            """,
            (session_id,),
        ).fetchone()
        if not sess:
            return None

        ev_rows = con.execute(
            """
            SELECT * FROM events
            WHERE session_id = ? OR parent_session_id = ?
            ORDER BY timestamp ASC, id ASC
            """,
            (session_id, session_id),
        ).fetchall()

        children = con.execute(
            "SELECT session_id, agent_id, started_at, ended_at, event_count FROM sessions WHERE parent_session_id = ?",
            (session_id,),
        ).fetchall()

    events = []
    cum_tokens = 0
    cum_cost = 0.0
    cost_spike_event = None
    max_step_cost = -1.0

    model_buckets: dict[str, dict[str, Any]] = {}
    tool_cat_counts: Counter[str] = Counter()
    model_switches: list[dict[str, Any]] = []
    last_req_model: Optional[str] = None
    tokenized_reqs = 0
    priced_reqs = 0

    for r in ev_rows:
        meta = json.loads(r["metadata_json"] or "{}")
        inp = r["input_tokens"]
        out = r["output_tokens"]
        cr = r["cache_read_tokens"]
        cw = r["cache_write_tokens"]
        rs = r["reasoning_tokens"]
        step_tok = (inp or 0) + (out or 0) + (cr or 0) + (cw or 0)
        cum_tokens += step_tok
        step_cost = r["estimated_usd"] or 0.0
        cum_cost += step_cost
        if step_cost > max_step_cost and step_cost > 0:
            max_step_cost = step_cost
            cost_spike_event = r["id"]

        if r["event_type"] == "model_request":
            m_key = r["model"] or "unknown"
            mb = model_buckets.setdefault(
                m_key,
                {
                    "model": r["model"],
                    "provider": r["provider"],
                    "requests": 0,
                    "pricedRequests": 0,
                    "inputTokens": 0,
                    "outputTokens": 0,
                    "cacheReadTokens": 0,
                    "cacheWriteTokens": 0,
                    "reasoningTokens": 0,
                    "estimatedUsd": 0.0,
                },
            )
            mb["requests"] += 1
            if inp is not None or out is not None:
                tokenized_reqs += 1
                mb["inputTokens"] += int(inp or 0)
                mb["outputTokens"] += int(out or 0)
                mb["cacheReadTokens"] += int(cr or 0)
                mb["cacheWriteTokens"] += int(cw or 0)
                mb["reasoningTokens"] += int(rs or 0)
            if r["estimated_usd"] is not None:
                priced_reqs += 1
                mb["pricedRequests"] += 1
                mb["estimatedUsd"] += float(r["estimated_usd"])
            if r["model"]:
                if last_req_model and last_req_model != r["model"]:
                    model_switches.append({
                        "eventId": r["id"],
                        "timestamp": r["timestamp"],
                        "fromModel": last_req_model,
                        "toModel": r["model"],
                    })
                last_req_model = r["model"]
        if meta.get("toolCategory"):
            tool_cat_counts[str(meta["toolCategory"])] += 1

        events.append({
            "id": r["id"],
            "agentId": r["agent_id"],
            "provider": r["provider"],
            "model": r["model"],
            "sessionId": r["session_id"],
            "parentSessionId": r["parent_session_id"],
            "projectId": r["project_id"],
            "timestamp": r["timestamp"],
            "durationMs": r["duration_ms"],
            "eventType": r["event_type"],
            "tokens": {
                "input": inp,
                "output": out,
                "cacheRead": cr,
                "cacheWrite": cw,
                "reasoning": rs,
            },
            "cost": {
                "actualUsd": r["actual_usd"],
                "estimatedUsd": round(r["estimated_usd"], 6) if r["estimated_usd"] is not None else None,
                "pricingVersion": r["pricing_version"],
            },
            "cumulativeTokens": cum_tokens,
            "cumulativeEstimatedUsd": round(cum_cost, 6),
            "status": r["status"],
            "sourceRecordId": r["source_record_id"],
            "sourceSchemaVersion": r["source_schema_version"],
            "measurement": r["measurement"],
            "metadata": meta,
        })

    top_requests = sorted(
        [
            {
                "id": e["id"],
                "timestamp": e["timestamp"],
                "model": e["model"],
                "inputTokens": e["tokens"]["input"],
                "outputTokens": e["tokens"]["output"],
                "cacheReadTokens": e["tokens"]["cacheRead"],
                "estimatedUsd": e["cost"]["estimatedUsd"],
                "totalTokens": (e["tokens"]["input"] or 0) + (e["tokens"]["output"] or 0) + (e["tokens"]["cacheRead"] or 0) + (e["tokens"]["cacheWrite"] or 0),
            }
            for e in events
            if e["eventType"] == "model_request" and (e["tokens"]["input"] is not None or e["tokens"]["output"] is not None)
        ],
        key=lambda x: (x["estimatedUsd"] or 0.0, x["totalTokens"]),
        reverse=True,
    )[:5]

    model_breakdown = sorted(
        [
            {
                **mb,
                "estimatedUsd": round(mb["estimatedUsd"], 6) if mb["pricedRequests"] > 0 else None,
            }
            for mb in model_buckets.values()
        ],
        key=lambda x: (x["estimatedUsd"] or 0.0, x["inputTokens"] + x["outputTokens"]),
        reverse=True,
    )

    return {
        "session": {
            "sessionId": sess["session_id"],
            "agentId": sess["agent_id"],
            "parentSessionId": sess["parent_session_id"],
            "projectId": sess["project_id"],
            "projectName": sess["project_name"],
            "startedAt": sess["started_at"],
            "endedAt": sess["ended_at"],
            "durationMs": sess["duration_ms"],
            "primaryModel": sess["primary_model"],
            "measurement": sess["measurement"],
            "eventCount": int(sess["event_count"]),
            "modelRequests": int(sess["model_requests"]),
            "toolCalls": int(sess["tool_calls"]),
            "errors": int(sess["errors"]),
            "retries": int(sess["retries"]),
            "inputTokens": sess["input_tokens"],
            "outputTokens": sess["output_tokens"],
            "cacheReadTokens": sess["cache_read_tokens"],
            "cacheWriteTokens": sess["cache_write_tokens"],
            "reasoningTokens": sess["reasoning_tokens"],
            "actualUsd": sess["actual_usd"],
            "estimatedUsd": round(sess["estimated_usd"], 4) if sess["estimated_usd"] is not None else None,
        },
        "childSessions": [dict(c) for c in children],
        "costSpikeEventId": cost_spike_event,
        "modelBreakdown": model_breakdown,
        "modelSwitches": model_switches,
        "topRequests": top_requests,
        "toolCategories": [{"category": k, "count": v} for k, v in tool_cat_counts.most_common()],
        "pricingCoverage": {
            "totalRequests": tokenized_reqs,
            "pricedRequests": priced_reqs,
            "coverageShare": round(priced_reqs / tokenized_reqs, 4) if tokenized_reqs > 0 else None,
        },
        "events": events,
    }


def list_projects(
    store: SQLiteStore,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_simulated: bool = False,
) -> list[dict[str, Any]]:
    where, params = _filter_clauses(date_from, date_to, None, None, None, include_simulated, "e")
    with store.connect() as con:
        rows = con.execute(
            f"""
            SELECT
                e.project_id,
                COALESCE(p.alias, p.label, e.project_id) AS name,
                p.alias AS alias,
                p.excluded AS excluded,
                COUNT(DISTINCT e.session_id) AS sessions,
                COUNT(DISTINCT e.day_local) AS active_days,
                COUNT(DISTINCT e.agent_id) AS agents_used,
                SUM(CASE WHEN e.event_type = 'model_request' THEN 1 ELSE 0 END) AS requests,
                SUM(CASE WHEN e.event_type = 'error' OR e.status = 'error' THEN 1 ELSE 0 END) AS errors,
                SUM(COALESCE(e.input_tokens, 0)) AS input_tokens,
                SUM(COALESCE(e.output_tokens, 0)) AS output_tokens,
                SUM(COALESCE(e.cache_read_tokens, 0)) AS cache_read_tokens,
                SUM(COALESCE(e.estimated_usd, 0.0)) AS estimated_usd
            FROM events e
            LEFT JOIN projects p ON p.project_id = e.project_id
            {where} {"AND" if where else "WHERE"} e.project_id IS NOT NULL
            GROUP BY e.project_id
            ORDER BY estimated_usd DESC, sessions DESC
            """,
            params,
        ).fetchall()

    return [
        {
            "projectId": r["project_id"],
            "name": r["name"],
            "alias": r["alias"],
            "excluded": bool(r["excluded"]),
            "sessions": int(r["sessions"]),
            "activeDays": int(r["active_days"]),
            "agentsUsed": int(r["agents_used"]),
            "requests": int(r["requests"]),
            "errors": int(r["errors"]),
            "inputTokens": int(r["input_tokens"]),
            "outputTokens": int(r["output_tokens"]),
            "cacheReadTokens": int(r["cache_read_tokens"]),
            "estimatedUsd": round(float(r["estimated_usd"]), 4),
        }
        for r in rows
    ]


def get_project_detail(store: SQLiteStore, project_id: str, git_repo_path: Optional[str] = None) -> Optional[dict[str, Any]]:
    with store.connect() as con:
        proj = con.execute("SELECT * FROM projects WHERE project_id = ?", (project_id,)).fetchone()
        sessions = list_sessions(store, project_id=project_id, include_simulated=True, limit=25)["items"]
        if not proj and not sessions:
            return None

        ev_rows = con.execute(
            """
            SELECT day_local, agent_id, model, event_type, input_tokens, cache_read_tokens, metadata_json, estimated_usd
            FROM events WHERE project_id = ? ORDER BY timestamp ASC
            """,
            (project_id,),
        ).fetchall()

    agents: Counter[str] = Counter()
    models: Counter[str] = Counter()
    file_reads: Counter[str] = Counter()
    daily_cost: defaultdict[str, float] = defaultdict(float)
    ctx_curve: list[dict[str, Any]] = []
    errors = 0

    for idx, r in enumerate(ev_rows):
        agents[r["agent_id"]] += 1
        if r["model"]:
            models[r["model"]] += 1
        daily_cost[r["day_local"]] += float(r["estimated_usd"] or 0.0)
        if r["event_type"] == "error":
            errors += 1
        meta = json.loads(r["metadata_json"] or "{}")
        if meta.get("fileName") and r["event_type"] == "file_read":
            file_reads[str(meta["fileName"])] += 1
        if meta.get("contextSizeTokens"):
            ctx_curve.append({"step": idx + 1, "tokens": int(meta["contextSizeTokens"])})

    git_commits: list[dict[str, Any]] = []
    if git_repo_path:
        rp = Path(git_repo_path).expanduser().resolve(strict=False)
        if (rp / ".git").exists():
            try:
                res = subprocess.run(
                    ["git", "-C", str(rp), "log", "-n", "12", "--date=iso-strict", "--pretty=format:%h%x09%ad%x09%s"],
                    capture_output=True,
                    text=True,
                    timeout=3.0,
                    check=False,
                )
                if res.returncode == 0:
                    for line in res.stdout.splitlines():
                        parts = line.split("\t", 2)
                        if len(parts) == 3:
                            git_commits.append({"hash": parts[0], "date": parts[1], "subject": parts[2]})
            except Exception:
                pass

    return {
        "projectId": project_id,
        "name": (proj["alias"] or proj["label"] or project_id) if proj else project_id,
        "alias": proj["alias"] if proj else None,
        "agents": [{"agentId": k, "events": v} for k, v in agents.most_common()],
        "models": [{"model": k, "events": v} for k, v in models.most_common()],
        "topSessions": sessions,
        "repeatedFiles": [{"fileName": k, "reads": v} for k, v in file_reads.most_common(12)],
        "dailyCost": [{"day": k, "estimatedUsd": round(v, 4)} for k, v in sorted(daily_cost.items())],
        "contextGrowth": ctx_curve[:200],
        "errors": errors,
        "gitCorrelationNote": "Read-only Git history shown for temporal context; commits are never automatically attributed to an AI agent.",
        "gitCommits": git_commits,
    }


def get_context_profile(
    store: SQLiteStore,
    session_id: Optional[str] = None,
    include_simulated: bool = False,
) -> dict[str, Any]:
    with store.connect() as con:
        clauses = ["1=1"]
        params: list[Any] = []
        if not include_simulated:
            clauses.append("measurement != 'simulated'")
        if session_id:
            clauses.append("session_id = ?")
            params.append(session_id)
        where = "WHERE " + " AND ".join(clauses)

        rows = con.execute(
            f"""
            SELECT session_id, timestamp, event_type, input_tokens, output_tokens,
                   cache_read_tokens, cache_write_tokens, reasoning_tokens, metadata_json
            FROM events {where}
            ORDER BY timestamp ASC
            """,
            params,
        ).fetchall()

    cached_ctx = 0
    uncached_input = 0
    generated_out = 0
    reasoning_tok = 0
    compactions = 0
    retries = 0
    errors = 0
    large_requests = 0
    file_reads_by_session: dict[str, Counter[str]] = defaultdict(Counter)
    ctx_window_series: list[dict[str, Any]] = []

    for r in rows:
        inp = int(r["input_tokens"] or 0)
        out = int(r["output_tokens"] or 0)
        cr = int(r["cache_read_tokens"] or 0)
        cw = int(r["cache_write_tokens"] or 0)
        rs = int(r["reasoning_tokens"] or 0)
        cached_ctx += cr + cw
        uncached_input += inp
        generated_out += out
        reasoning_tok += rs

        if r["event_type"] == "context_compaction":
            compactions += 1
        elif r["event_type"] == "retry":
            retries += 1
        elif r["event_type"] == "error":
            errors += 1

        meta = json.loads(r["metadata_json"] or "{}")
        if r["event_type"] == "file_read" and meta.get("fileName"):
            file_reads_by_session[r["session_id"]][str(meta["fileName"])] += 1

        ctx_sz = int(meta.get("contextSizeTokens") or (inp + cr + cw))
        if r["event_type"] == "model_request" and ctx_sz > 0:
            if ctx_sz >= 100_000:
                large_requests += 1
            if len(ctx_window_series) < 250:
                ctx_window_series.append({
                    "timestamp": r["timestamp"],
                    "uncachedInput": inp,
                    "cachedContext": cr + cw,
                    "output": out,
                })

    repeated_reads: list[dict[str, Any]] = []
    for sid, counts in file_reads_by_session.items():
        for fname, cnt in counts.items():
            if cnt >= 3:
                repeated_reads.append({"sessionId": sid, "fileName": fname, "count": cnt})
    repeated_reads.sort(key=lambda x: x["count"], reverse=True)

    categories = [
        {"category": "Cached context (cache read + write)", "tokens": cached_ctx, "measured": True},
        {"category": "Uncached prompt & file/tool context", "tokens": uncached_input, "measured": True},
        {"category": "Generated output", "tokens": generated_out, "measured": True},
        {"category": "Reasoning tokens (where reported)", "tokens": reasoning_tok, "measured": True},
    ]

    inefficiencies: list[dict[str, Any]] = []
    if repeated_reads:
        inefficiencies.append({
            "kind": "repeated_file_reads",
            "severity": "medium",
            "title": "Repeated file reads detected",
            "detail": f"{len(repeated_reads)} file(s) were read 3+ times in the same session (top: {repeated_reads[0]['fileName']} x{repeated_reads[0]['count']}).",
        })
    if compactions > 0:
        inefficiencies.append({
            "kind": "frequent_compaction",
            "severity": "medium",
            "title": "Context compaction triggered",
            "detail": f"Observed {compactions} context compaction event(s); splitting long tasks into focused sessions reduces re-summarization overhead.",
        })
    if large_requests > 0:
        inefficiencies.append({
            "kind": "large_requests",
            "severity": "high" if large_requests >= 10 else "low",
            "title": "100K+ context requests",
            "detail": f"{large_requests} model request(s) exceeded 100,000 input+cache context tokens.",
        })
    if errors >= 3 or retries >= 3:
        inefficiencies.append({
            "kind": "failed_loops",
            "severity": "high",
            "title": "Repeated errors or retries",
            "detail": f"Detected {errors} error event(s) and {retries} retry event(s) contributing to context bloat.",
        })

    return {
        "methodologyNote": (
            "Context composition only attributes categories explicitly reported by local agent logs "
            "(cached context, uncached input, output, reasoning). System prompts vs tool outputs are not "
            "fabricated when providers omit sub-category token counts."
        ),
        "categories": categories,
        "windowSeries": ctx_window_series,
        "inefficiencies": inefficiencies,
        "repeatedFileReads": repeated_reads[:20],
    }

"""Cost Explorer request-level queries and Data Quality / Provenance diagnostics."""

from __future__ import annotations

import json
from typing import Any, Optional

from scanner.adapters.registry import build_adapters
from scanner.pricing import PricingRegistry
from scanner.storage.sqlite_store import SQLiteStore


def list_cost_events(
    store: SQLiteStore,
    *,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    agent_id: Optional[str] = None,
    model: Optional[str] = None,
    provider: Optional[str] = None,
    project_id: Optional[str] = None,
    session_id: Optional[str] = None,
    token_category: Optional[str] = None,
    pricing_confidence: Optional[str] = None,
    billing_mode: Optional[str] = None,
    sort_by: str = "estimated_usd",
    sort_dir: str = "desc",
    include_simulated: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    clauses = ["e.event_type = 'model_request'", "(e.input_tokens IS NOT NULL OR e.output_tokens IS NOT NULL)"]
    params: list[Any] = []

    if not include_simulated:
        clauses.append("e.measurement != 'simulated'")
    if date_from:
        clauses.append("e.day_local >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("e.day_local <= ?")
        params.append(date_to)
    if agent_id:
        clauses.append("e.agent_id = ?")
        params.append(agent_id)
    if model:
        clauses.append("e.model = ?")
        params.append(model)
    if provider:
        clauses.append("e.provider = ?")
        params.append(provider)
    if project_id:
        clauses.append("e.project_id = ?")
        params.append(project_id)
    if session_id:
        clauses.append("e.session_id = ?")
        params.append(session_id)
    if pricing_confidence:
        clauses.append("COALESCE(e.pricing_confidence, 'unavailable') = ?")
        params.append(pricing_confidence)
    if billing_mode:
        clauses.append("COALESCE(e.billing_mode, 'standard') = ?")
        params.append(billing_mode)

    tok_col_map = {
        "input": "e.input_tokens",
        "output": "e.output_tokens",
        "cache_read": "e.cache_read_tokens",
        "cache_write": "e.cache_write_tokens",
        "reasoning": "e.reasoning_tokens",
    }
    if token_category and token_category in tok_col_map:
        clauses.append(f"COALESCE({tok_col_map[token_category]}, 0) > 0")

    where = "WHERE " + " AND ".join(clauses)
    sort_col_map = {
        "estimated_usd": "COALESCE(e.estimated_usd, -1)",
        "timestamp": "e.timestamp",
        "input_tokens": "COALESCE(e.input_tokens, 0)",
        "output_tokens": "COALESCE(e.output_tokens, 0)",
        "cache_read_tokens": "COALESCE(e.cache_read_tokens, 0)",
    }
    order_col = sort_col_map.get(sort_by, "COALESCE(e.estimated_usd, -1)")
    order_dir = "ASC" if sort_dir.lower() == "asc" else "DESC"

    with store.connect() as con:
        rows = con.execute(
            f"""
            SELECT e.*, COALESCE(p.alias, p.label, e.project_id) AS project_name
            FROM events e
            LEFT JOIN projects p ON p.project_id = e.project_id
            {where}
            ORDER BY {order_col} {order_dir}, e.timestamp DESC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()

        total_row = con.execute(
            f"SELECT COUNT(*) AS c FROM events e {where}",
            params,
        ).fetchone()

    items = []
    for r in rows:
        meta = json.loads(r["metadata_json"] or "{}")
        calc = meta.get("costCalculation")
        items.append({
            "id": r["id"],
            "timestamp": r["timestamp"],
            "agentId": r["agent_id"],
            "provider": r["provider"],
            "model": r["model"],
            "sessionId": r["session_id"],
            "projectId": r["project_id"],
            "projectName": r["project_name"],
            "inputTokens": r["input_tokens"],
            "outputTokens": r["output_tokens"],
            "cacheReadTokens": r["cache_read_tokens"],
            "cacheWriteTokens": r["cache_write_tokens"],
            "reasoningTokens": r["reasoning_tokens"],
            "actualUsd": r["actual_usd"],
            "estimatedUsd": r["estimated_usd"],
            "pricingVersion": r["pricing_version"],
            "pricingConfidence": r["pricing_confidence"] or ("unavailable" if r["estimated_usd"] is None else "exact"),
            "billingMode": r["billing_mode"] or "standard",
            "measurement": r["measurement"],
            "costCalculation": calc,
            "sourceRecordId": r["source_record_id"],
        })

    return {"total": int(total_row["c"] or 0), "items": items}


def get_data_quality(store: SQLiteStore, pricing: Optional[PricingRegistry] = None) -> dict[str, Any]:
    reg = pricing or PricingRegistry.load()
    all_adapters = build_adapters(reg)
    installations = store.list_installations()
    inst_by_agent = {i["agentId"]: i for i in installations}

    with store.connect() as con:
        ev_stats = con.execute(
            """
            SELECT
                COUNT(*) AS total_events,
                SUM(CASE WHEN event_type = 'model_request' AND (input_tokens IS NOT NULL OR output_tokens IS NOT NULL) THEN 1 ELSE 0 END) AS tokenized_requests,
                SUM(CASE WHEN event_type = 'model_request' AND estimated_usd IS NOT NULL THEN 1 ELSE 0 END) AS priced_requests,
                SUM(CASE WHEN input_tokens IS NOT NULL THEN 1 ELSE 0 END) AS has_input,
                SUM(CASE WHEN output_tokens IS NOT NULL THEN 1 ELSE 0 END) AS has_output,
                SUM(CASE WHEN cache_read_tokens IS NOT NULL THEN 1 ELSE 0 END) AS has_cache_read,
                SUM(CASE WHEN reasoning_tokens IS NOT NULL THEN 1 ELSE 0 END) AS has_reasoning,
                SUM(CASE WHEN actual_usd IS NOT NULL THEN 1 ELSE 0 END) AS has_actual_cost,
                SUM(CASE WHEN duration_ms IS NOT NULL THEN 1 ELSE 0 END) AS has_duration,
                MIN(timestamp) AS earliest_ts,
                MAX(timestamp) AS latest_ts
            FROM events
            WHERE measurement != 'simulated'
            """
        ).fetchone()

        unknown_rows = con.execute(
            """
            SELECT model, COUNT(*) AS requests, SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0)) AS tokens
            FROM events
            WHERE measurement != 'simulated'
              AND event_type = 'model_request'
              AND model IS NOT NULL AND model != ''
              AND estimated_usd IS NULL
              AND (input_tokens IS NOT NULL OR output_tokens IS NOT NULL)
            GROUP BY model
            ORDER BY requests DESC
            """
        ).fetchall()

        last_scan = con.execute(
            "SELECT * FROM scan_runs ORDER BY started_at DESC LIMIT 1"
        ).fetchone()

        conf_rows = con.execute(
            """
            SELECT COALESCE(pricing_confidence, 'unknown') AS conf, COUNT(*) AS cnt
            FROM events
            WHERE measurement != 'simulated' AND event_type = 'model_request'
              AND (input_tokens IS NOT NULL OR output_tokens IS NOT NULL)
            GROUP BY conf
            """
        ).fetchall()

    tok_reqs = int(ev_stats["tokenized_requests"] or 0)
    priced_reqs = int(ev_stats["priced_requests"] or 0)
    total_ev = int(ev_stats["total_events"] or 0)

    agent_rows = []
    for ad in all_adapters:
        inst = inst_by_agent.get(ad.id)
        agent_rows.append({
            "agentId": ad.id,
            "name": ad.name,
            "detected": inst is not None,
            "enabled": inst["enabled"] if inst else False,
            "capabilities": inst["capabilities"] if inst else None,
        })

    return {
        "provenanceLegend": [
            {"category": "Observed", "description": "Read directly from local agent logs or SQLite databases without modification."},
            {"category": "Calculated", "description": "Derived deterministically from observed events (e.g., cumulative token deltas, ratios)."},
            {"category": "User supplied", "description": "Subscriptions, custom prices, project aliases, and hardware inputs entered by you."},
            {"category": "Estimated", "description": "API-equivalent valuation computed using the versioned pricing registry."},
            {"category": "Simulated", "description": "Hypothetical substitution routing or explicitly seeded demo datasets."},
            {"category": "Unavailable", "description": "Not exposed by the source tool or unknown model pricing; kept null rather than zeroed."},
        ],
        "pricingRegistry": {
            "version": reg.version,
            "updatedAt": reg.updated_at,
            "modelsCount": len(reg.models),
            "customPricesCount": len(reg.custom_prices),
        },
        "lastScan": dict(last_scan) if last_scan else None,
        "coverage": {
            "totalEvents": total_ev,
            "tokenizedRequests": tok_reqs,
            "pricedRequests": priced_reqs,
            "pricedShare": round(priced_reqs / tok_reqs, 4) if tok_reqs > 0 else None,
            "earliestTimestamp": ev_stats["earliest_ts"],
            "latestTimestamp": ev_stats["latest_ts"],
            "fieldAvailability": {
                "inputTokens": int(ev_stats["has_input"] or 0),
                "outputTokens": int(ev_stats["has_output"] or 0),
                "cacheReadTokens": int(ev_stats["has_cache_read"] or 0),
                "reasoningTokens": int(ev_stats["has_reasoning"] or 0),
                "actualCost": int(ev_stats["has_actual_cost"] or 0),
                "measuredDuration": int(ev_stats["has_duration"] or 0),
            },
        },
        "confidenceBreakdown": [{"confidence": r["conf"], "requests": int(r["cnt"])} for r in conf_rows],
        "unknownModels": [
            {"model": r["model"], "requests": int(r["requests"]), "tokens": int(r["tokens"])}
            for r in unknown_rows
        ],
        "agents": agent_rows,
    }

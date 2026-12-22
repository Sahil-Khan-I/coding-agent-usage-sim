"""Pricing registry audit and database integrity diagnostics."""

from __future__ import annotations

import json
from typing import Any, Optional

from scanner.pricing import PricingRegistry
from scanner.security.guards import sanitize_model_label
from scanner.storage.sqlite_store import SQLiteStore


def audit_pricing_coverage(
    store: SQLiteStore,
    pricing: Optional[PricingRegistry] = None,
) -> dict[str, Any]:
    reg = store.load_effective_pricing(pricing)
    with store.connect() as con:
        rows = con.execute(
            """
            SELECT
                agent_id,
                provider,
                model,
                COUNT(*) AS requests,
                SUM(CASE WHEN estimated_usd IS NOT NULL THEN 1 ELSE 0 END) AS priced_requests,
                SUM(CASE WHEN estimated_usd IS NULL THEN 1 ELSE 0 END) AS unpriced_requests,
                SUM(COALESCE(input_tokens, 0)) AS input_tokens,
                SUM(COALESCE(output_tokens, 0)) AS output_tokens,
                SUM(COALESCE(cache_read_tokens, 0)) AS cache_read_tokens,
                SUM(COALESCE(cache_write_tokens, 0)) AS cache_write_tokens,
                MAX(timestamp) AS last_seen
            FROM events
            WHERE event_type = 'model_request'
              AND measurement != 'simulated'
              AND (input_tokens IS NOT NULL OR output_tokens IS NOT NULL)
            GROUP BY agent_id, provider, model
            ORDER BY (SUM(COALESCE(input_tokens, 0)) + SUM(COALESCE(output_tokens, 0)) + SUM(COALESCE(cache_read_tokens, 0)) + SUM(COALESCE(cache_write_tokens, 0))) DESC
            """
        ).fetchall()

    items: list[dict[str, Any]] = []
    total_reqs = 0
    priced_reqs = 0
    total_io_tokens = 0
    priced_io_tokens = 0
    total_all_tokens = 0
    priced_all_tokens = 0

    for r in rows:
        raw_m = r["model"]
        norm_m = sanitize_model_label(raw_m) if raw_m else None
        prov = r["provider"] or reg.classify_provider(norm_m)
        reqs = int(r["requests"] or 0)
        p_reqs = int(r["priced_requests"] or 0)
        u_reqs = int(r["unpriced_requests"] or 0)
        inp = int(r["input_tokens"] or 0)
        out = int(r["output_tokens"] or 0)
        cr = int(r["cache_read_tokens"] or 0)
        cw = int(r["cache_write_tokens"] or 0)
        io_tok = inp + out
        all_tok = inp + out + cr + cw

        total_reqs += reqs
        priced_reqs += p_reqs
        total_io_tokens += io_tok
        total_all_tokens += all_tok
        if p_reqs > 0:
            priced_io_tokens += int(io_tok * (p_reqs / reqs))
            priced_all_tokens += int(all_tok * (p_reqs / reqs))

        if prov == "local":
            matched_id = "local-open-weight"
            status = "local_zero"
            failure_reason = None
        else:
            spec, conf, _ = reg.resolve(norm_m)
            matched_id = spec.get("id") if spec else None
            if spec is not None and u_reqs == 0:
                status = f"priced ({conf})"
                failure_reason = None
            elif spec is not None and u_reqs > 0:
                status = "needs_reprice"
                failure_reason = "Registry match exists; run reprice to calculate historical rows"
            elif not raw_m or norm_m in ("default", "auto", "unknown"):
                status = "unpriced"
                failure_reason = "Ambiguous or missing model identifier in source log"
            else:
                status = "unpriced"
                failure_reason = f"Model '{norm_m}' not found in pricing registry v{reg.version}"

        items.append({
            "agentId": r["agent_id"],
            "rawModel": raw_m,
            "normalizedModel": norm_m,
            "provider": prov,
            "requests": reqs,
            "pricedRequests": p_reqs,
            "unpricedRequests": u_reqs,
            "inputTokens": inp,
            "outputTokens": out,
            "cacheReadTokens": cr,
            "cacheWriteTokens": cw,
            "totalTokens": all_tok,
            "matchedPricingId": matched_id,
            "pricingStatus": status,
            "failureReason": failure_reason,
            "lastSeen": r["last_seen"],
        })

    req_cov = round(100.0 * priced_reqs / total_reqs, 2) if total_reqs > 0 else 100.0
    io_cov = round(100.0 * priced_io_tokens / total_io_tokens, 2) if total_io_tokens > 0 else 100.0
    all_cov = round(100.0 * priced_all_tokens / total_all_tokens, 2) if total_all_tokens > 0 else 100.0

    return {
        "pricingVersion": reg.version,
        "summary": {
            "totalTokenizedRequests": total_reqs,
            "pricedRequests": priced_reqs,
            "unpricedRequests": total_reqs - priced_reqs,
            "requestCoveragePct": req_cov,
            "totalInputOutputTokens": total_io_tokens,
            "pricedInputOutputTokens": priced_io_tokens,
            "tokenWeightedIoCoveragePct": io_cov,
            "totalAllTokens": total_all_tokens,
            "tokenWeightedAllCoveragePct": all_cov,
        },
        "models": items,
    }


def run_integrity_audit(
    store: SQLiteStore,
    pricing: Optional[PricingRegistry] = None,
) -> dict[str, Any]:
    audit = audit_pricing_coverage(store, pricing)
    with store.connect() as con:
        dup_events = con.execute(
            "SELECT COUNT(*) AS c FROM (SELECT agent_id, source_record_id FROM events GROUP BY agent_id, source_record_id HAVING COUNT(*) > 1)"
        ).fetchone()["c"]
        orphan_events = con.execute(
            "SELECT COUNT(*) AS c FROM events e LEFT JOIN sessions s ON s.session_id = e.session_id WHERE s.session_id IS NULL"
        ).fetchone()["c"]
        ev_usd = con.execute(
            "SELECT SUM(COALESCE(estimated_usd, 0.0)) AS s FROM events WHERE measurement != 'simulated'"
        ).fetchone()["s"] or 0.0
        rollup_usd = con.execute(
            "SELECT SUM(COALESCE(estimated_usd, 0.0)) AS s FROM daily_rollups WHERE measurement != 'simulated'"
        ).fetchone()["s"] or 0.0
        sess_usd = con.execute(
            "SELECT SUM(COALESCE(estimated_usd, 0.0)) AS s FROM sessions WHERE measurement != 'simulated'"
        ).fetchone()["s"] or 0.0
        sess_cnt = con.execute("SELECT COUNT(*) AS c FROM sessions WHERE measurement != 'simulated'").fetchone()["c"]
        earliest = con.execute("SELECT MIN(started_at) AS ts FROM sessions WHERE measurement != 'simulated'").fetchone()["ts"]
        latest = con.execute("SELECT MAX(started_at) AS ts FROM sessions WHERE measurement != 'simulated'").fetchone()["ts"]
        last_scan = con.execute("SELECT finished_at, status FROM scan_runs ORDER BY started_at DESC LIMIT 1").fetchone()

    rollup_drift = abs(float(ev_usd) - float(rollup_usd))
    sess_drift = abs(float(ev_usd) - float(sess_usd))

    unresolved_models = [m for m in audit["models"] if m["unpricedRequests"] > 0]
    findings: list[dict[str, str]] = []
    if unresolved_models:
        findings.append({
            "severity": "warning",
            "message": f"{len(unresolved_models)} model group(s) have unpriced tokenized requests ({audit['summary']['unpricedRequests']} requests).",
            "action": "Open Coverage & Diagnostics or run `agentscope reprice`",
        })
    if rollup_drift > 0.01 or sess_drift > 0.01:
        findings.append({
            "severity": "warning",
            "message": f"Rollup/session USD drift detected (events=${ev_usd:.4f}, rollups=${rollup_usd:.4f}, sessions=${sess_usd:.4f}).",
            "action": "Run `agentscope reprice` to rebuild rollups",
        })

    return {
        "healthy": int(dup_events) == 0 and int(orphan_events) == 0 and rollup_drift <= 0.01 and sess_drift <= 0.01,
        "duplicateSourceRecords": int(dup_events),
        "orphanEvents": int(orphan_events),
        "eventsEstimatedUsd": round(float(ev_usd), 4),
        "rollupsEstimatedUsd": round(float(rollup_usd), 4),
        "sessionsEstimatedUsd": round(float(sess_usd), 4),
        "rollupDriftUsd": round(rollup_drift, 6),
        "sessionDriftUsd": round(sess_drift, 6),
        "totalSessions": int(sess_cnt),
        "earliestSessionAt": earliest,
        "latestSessionAt": latest,
        "lastScanAt": last_scan["finished_at"] if last_scan else None,
        "pricingCoverage": audit["summary"],
        "unresolvedModelsCount": len(unresolved_models),
        "findings": findings,
    }

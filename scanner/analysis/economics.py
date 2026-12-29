"""Project & repository economics, subscription allocation, and 30-day burn-rate forecasting."""

from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from scanner.analysis.billing_blocks import compute_billing_blocks
from scanner.analysis.queries import get_budget_status, get_overview, list_projects
from scanner.storage.sqlite_store import SQLiteStore


def get_economics_intelligence(
    store: SQLiteStore,
    *,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    include_simulated: bool = False,
    block_hours: int = 5,
) -> dict[str, Any]:
    ov = get_overview(store, date_from=date_from, date_to=date_to, include_simulated=include_simulated)
    projects = list_projects(store, date_from=date_from, date_to=date_to, include_simulated=include_simulated)
    budgets = get_budget_status(store)
    blocks = compute_billing_blocks(store, block_hours=block_hours, include_simulated=include_simulated, limit=12)

    with store.connect() as con:
        sub_rows = con.execute("SELECT id, provider, plan_name, monthly_usd, fx_rate_to_usd, tax_rate_pct FROM subscriptions").fetchall()
    monthly_sub_usd = sum(
        float(r["monthly_usd"] or 0.0) * float(r["fx_rate_to_usd"] or 1.0) * (1.0 + float(r["tax_rate_pct"] or 0.0) / 100.0)
        for r in sub_rows
    )

    total_api_usd = float(ov["totals"].get("estimatedUsd") or 0.0)
    total_reqs = max(1, int(ov["totals"].get("modelRequests") or 0))
    active_days = max(1, int(ov["totals"].get("activeDays") or 0))

    # Forecast 30-day API-equivalent run rate from observed window
    daily_rows = ov.get("daily") or []
    if daily_rows:
        span_days = max(1, len(daily_rows))
        d_min = dt.date.fromisoformat(daily_rows[0]["day"])
        d_max = dt.date.fromisoformat(daily_rows[-1]["day"])
        calendar_span = max(span_days, (d_max - d_min).days + 1)
    else:
        calendar_span = 1
    avg_daily_usd = total_api_usd / calendar_span
    forecast_30d_usd = round(avg_daily_usd * 30.0, 2)

    # Allocate flat monthly subscription across projects proportionally by token/request share
    total_proj_tokens = sum(p["inputTokens"] + p["outputTokens"] + p["cacheReadTokens"] for p in projects)
    proj_items = []
    for p in projects:
        tok = p["inputTokens"] + p["outputTokens"] + p["cacheReadTokens"]
        share = (tok / total_proj_tokens) if total_proj_tokens > 0 else (p["requests"] / total_reqs)
        alloc_sub = round(monthly_sub_usd * share, 2) if monthly_sub_usd > 0 else 0.0
        denom_cache = p["inputTokens"] + p["cacheReadTokens"]
        cache_hit = round(p["cacheReadTokens"] / denom_cache, 4) if denom_cache > 0 else None
        err_rate = round(p["errors"] / max(1, p["requests"]), 4) if p["requests"] > 0 else 0.0
        proj_items.append({
            "projectId": p["projectId"],
            "name": p["name"],
            "sessions": p["sessions"],
            "activeDays": p["activeDays"],
            "requests": p["requests"],
            "errors": p["errors"],
            "errorRate": err_rate,
            "totalTokens": tok,
            "cacheHitShare": cache_hit,
            "estimatedApiUsd": round(p["estimatedUsd"], 4),
            "allocatedSubscriptionUsd": alloc_sub,
            "usageShare": round(share, 4),
            "costPerSessionUsd": round(p["estimatedUsd"] / max(1, p["sessions"]), 4),
        })

    return {
        "summary": {
            "totalApiEquivUsd": round(total_api_usd, 4),
            "monthlySubscriptionUsd": round(monthly_sub_usd, 2),
            "activeDays": active_days,
            "avgDailyApiUsd": round(avg_daily_usd, 4),
            "forecast30dApiUsd": forecast_30d_usd,
            "subscriptionsCount": len(sub_rows),
        },
        "budgets": budgets,
        "billingBlocks": blocks,
        "projects": proj_items,
        "methodologyNote": (
            "API-equivalent cost reflects public list rates for observed tokens and is strictly separated from "
            "actual billed invoices and flat subscriptions. Subscription allocation uses proportional token share "
            "for internal cost-center estimation only."
        ),
    }

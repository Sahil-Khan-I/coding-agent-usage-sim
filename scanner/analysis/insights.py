"""Deterministic rule-based insights engine (no LLM required)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from scanner.analysis.queries import get_context_profile, get_overview, list_projects, list_sessions
from scanner.storage.sqlite_store import SQLiteStore


def generate_insights(store: SQLiteStore, include_simulated: bool = False) -> list[dict[str, Any]]:
    insights: list[dict[str, Any]] = []
    overview = get_overview(store, include_simulated=include_simulated)
    totals = overview["totals"]
    if totals["totalEvents"] == 0:
        return []

    # 1. Period-over-period input token delta (last 7 days vs prior 7 days)
    today = dt.date.today()
    d_cur_start = (today - dt.timedelta(days=6)).isoformat()
    d_prev_start = (today - dt.timedelta(days=13)).isoformat()
    d_prev_end = (today - dt.timedelta(days=7)).isoformat()
    cur_7 = get_overview(store, date_from=d_cur_start, date_to=today.isoformat(), include_simulated=include_simulated)["totals"]
    prev_7 = get_overview(store, date_from=d_prev_start, date_to=d_prev_end, include_simulated=include_simulated)["totals"]

    cur_in = cur_7["inputTokens"] or 0
    prev_in = prev_7["inputTokens"] or 0
    if prev_in > 0 and cur_in > 0:
        pct = ((cur_in - prev_in) / prev_in) * 100.0
        if abs(pct) >= 15.0:
            direction = "increased" if pct > 0 else "decreased"
            insights.append({
                "id": "period-input-delta",
                "category": "trend",
                "severity": "info" if pct < 25 else "medium",
                "title": f"7-day input tokens {direction} by {abs(pct):.0f}%",
                "evidence": f"Current 7d uncached input: {cur_in:,} tokens vs prior 7d baseline: {prev_in:,} tokens.",
                "metric": f"{pct:+.1f}%",
                "baseline": f"{prev_in:,} tokens (prior 7d)",
                "confidence": "observed",
                "link": "/",
                "recommendation": "Review recent high-volume sessions to confirm whether context size or session count drove the shift.",
            })

    # 2. Cost concentration (Pareto across sessions)
    sessions = list_sessions(store, include_simulated=include_simulated, limit=200)["items"]
    costed = [s for s in sessions if (s["estimatedUsd"] or 0.0) > 0]
    total_est = sum(s["estimatedUsd"] or 0.0 for s in costed)
    if len(costed) >= 3 and total_est > 0:
        top3 = costed[:3]
        top3_usd = sum(s["estimatedUsd"] or 0.0 for s in top3)
        share = top3_usd / total_est
        if share >= 0.45:
            insights.append({
                "id": "session-cost-concentration",
                "category": "cost",
                "severity": "medium",
                "title": f"Top 3 sessions account for {share * 100:.0f}% of estimated usage cost",
                "evidence": f"${top3_usd:.2f} out of ${total_est:.2f} API-equivalent spend across {len(costed)} costed sessions.",
                "metric": f"{share * 100:.0f}% share",
                "baseline": f"Mean ${total_est / len(costed):.2f} / session",
                "confidence": "observed",
                "link": f"/sessions/{top3[0]['sessionId']}",
                "recommendation": "Inspect the top session timeline to see which turns caused context or output spikes.",
            })

    # 3. Cache utilization comparison across projects
    projects = [p for p in list_projects(store, include_simulated=include_simulated) if (p["inputTokens"] + p["cacheReadTokens"]) > 10_000]
    if len(projects) >= 2:
        rates = []
        for p in projects:
            denom = p["inputTokens"] + p["cacheReadTokens"]
            rates.append((p["cacheReadTokens"] / denom if denom > 0 else 0.0, p))
        rates.sort(key=lambda x: x[0])
        low_r, low_p = rates[0]
        median_r = rates[len(rates) // 2][0]
        if median_r - low_r >= 0.15:
            insights.append({
                "id": f"cache-gap-{low_p['projectId']}",
                "category": "efficiency",
                "severity": "medium",
                "title": f"Lower cache utilization in {low_p['name']}",
                "evidence": f"Cache hit share is {low_r * 100:.1f}% vs {median_r * 100:.1f}% median across your other projects.",
                "metric": f"{low_r * 100:.1f}% cache hit",
                "baseline": f"{median_r * 100:.1f}% project median",
                "confidence": "observed",
                "link": "/projects",
                "recommendation": "Avoid frequent full-context resets or interleaved uncached file injections to preserve prompt prefixes.",
            })

    # 4. Context inefficiencies (repeated file reads / failures)
    ctx = get_context_profile(store, include_simulated=include_simulated)
    for ineff in ctx["inefficiencies"][:2]:
        insights.append({
            "id": f"ctx-{ineff['kind']}",
            "category": "context",
            "severity": ineff["severity"],
            "title": ineff["title"],
            "evidence": ineff["detail"],
            "metric": ineff["kind"].replace("_", " "),
            "baseline": "0 occurrences target",
            "confidence": "observed",
            "link": "/context",
            "recommendation": "Inspect the Context Profiler to locate the sessions and files driving redundant turns.",
        })

    # 5. Model substitution opportunity
    models = overview["models"]
    frontier_usd = sum(m["estimatedUsd"] for m in models if m["tier"] == "frontier")
    total_model_usd = sum(m["estimatedUsd"] for m in models)
    if total_model_usd > 0 and frontier_usd / total_model_usd >= 0.60:
        insights.append({
            "id": "routing-opportunity",
            "category": "simulation",
            "severity": "info",
            "title": f"{frontier_usd / total_model_usd * 100:.0f}% of API-equivalent spend is on frontier models",
            "evidence": f"${frontier_usd:.2f} of ${total_model_usd:.2f} went to frontier-tier models.",
            "metric": f"${frontier_usd:.2f} frontier",
            "baseline": "Mixed tier routing policy",
            "confidence": "estimated",
            "link": "/simulator",
            "recommendation": "Use the Substitution Simulator to model routing simple/high-volume turns to standard, light, or local models.",
        })

    return insights

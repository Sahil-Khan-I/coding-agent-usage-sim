"""Deterministic rule-based insights engine with expandable calculation evidence (no LLM required)."""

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

    # 1. Cache utilization insight
    inp = totals["inputTokens"]
    cr = totals["cacheReadTokens"]
    cw = totals["cacheWriteTokens"] or 0
    if inp is not None and cr is not None and (inp + cr) > 0:
        denom = inp + cr + cw
        share = cr / denom
        insights.append({
            "id": "cache-utilization-summary",
            "category": "efficiency",
            "severity": "info" if share >= 0.5 else "medium",
            "title": f"Cached input represented {share * 100:.1f}% of observed input context",
            "evidence": f"{cr:,} cache-read tokens out of {denom:,} total input-side tokens.",
            "metric": f"{share * 100:.1f}% cache hit",
            "baseline": "50%+ healthy prefix reuse",
            "confidence": "observed",
            "link": "/context",
            "recommendation": "High prefix cache reuse lowers API-equivalent input cost substantially compared with uncached prompts.",
            "calculation": f"cacheRead ({cr:,}) / (uncachedInput ({inp:,}) + cacheRead ({cr:,}) + cacheWrite ({cw:,})) = {share:.4f}",
        })

    # 2. Period-over-period input token delta (last 7 days vs prior 7 days)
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
                "title": f"7-day uncached input tokens {direction} by {abs(pct):.0f}%",
                "evidence": f"Last 7d: {cur_in:,} tokens vs prior 7d: {prev_in:,} tokens.",
                "metric": f"{pct:+.1f}%",
                "baseline": f"{prev_in:,} tokens (prior 7d)",
                "confidence": "observed",
                "link": "/",
                "recommendation": "Review recent high-volume sessions to confirm whether task complexity or context growth drove the change.",
                "calculation": f"({cur_in:,} - {prev_in:,}) / {prev_in:,} = {pct:+.2f}%",
            })

    # 3. Cost concentration (Pareto across sessions)
    sessions = list_sessions(store, include_simulated=include_simulated, limit=200)["items"]
    costed = [s for s in sessions if (s["estimatedUsd"] or 0.0) > 0]
    total_est = sum(s["estimatedUsd"] or 0.0 for s in costed)
    if len(costed) >= 3 and total_est > 0:
        top3 = costed[:3]
        top3_usd = sum(s["estimatedUsd"] or 0.0 for s in top3)
        share = top3_usd / total_est
        if share >= 0.35:
            top3_str = ", ".join(f"${s['estimatedUsd']:.2f}" for s in top3)
            insights.append({
                "id": "session-cost-concentration",
                "category": "cost",
                "severity": "medium",
                "title": f"Top 3 sessions accounted for {share * 100:.0f}% of estimated API expenditure",
                "evidence": f"${top3_usd:.2f} out of ${total_est:.2f} across {len(costed)} priced sessions.",
                "metric": f"{share * 100:.0f}% share",
                "baseline": f"Mean ${total_est / len(costed):.2f} / session",
                "confidence": "calculated",
                "link": f"/sessions/{top3[0]['sessionId']}",
                "recommendation": "Open the Session Profiler to inspect where context window growth accelerated.",
                "calculation": f"sum(top3: {top3_str}) / ${total_est:.2f} = {share * 100:.1f}%",
            })

    # 4. Expenditure per active coding hour & input:output ratio
    active_hrs = (totals["activeTimeMs"] or 0) / 3_600_000.0
    if active_hrs >= 0.5 and totals["estimatedUsd"] is not None:
        usd_per_hr = totals["estimatedUsd"] / active_hrs
        insights.append({
            "id": "expenditure-per-hour",
            "category": "cost",
            "severity": "info",
            "title": f"Estimated API rate of ${usd_per_hr:.2f} per active session hour",
            "evidence": f"${totals['estimatedUsd']:.2f} API-equivalent across {active_hrs:.1f}h of active session spans.",
            "metric": f"${usd_per_hr:.2f}/hr",
            "baseline": "Observational session span rate",
            "confidence": "calculated",
            "link": "/costs",
            "recommendation": "Compare this effective API hourly rate against flat monthly subscription plans in Cost Intelligence.",
            "calculation": f"${totals['estimatedUsd']:.2f} / {active_hrs:.2f}h = ${usd_per_hr:.2f}/hr",
        })

    # 5. Cache utilization comparison across projects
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
                "evidence": f"Cache hit share is {low_r * 100:.1f}% vs {median_r * 100:.1f}% project median.",
                "metric": f"{low_r * 100:.1f}% cache hit",
                "baseline": f"{median_r * 100:.1f}% median",
                "confidence": "observed",
                "link": "/projects",
                "recommendation": "Keep system/repo prefixes stable across turns to improve prompt cache hits.",
                "calculation": f"{low_p['cacheReadTokens']:,} / ({low_p['inputTokens']:,} + {low_p['cacheReadTokens']:,}) = {low_r * 100:.1f}%",
            })

    # 6. Context inefficiencies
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
            "recommendation": "Inspect the Context Profiler to isolate redundant reads or error loops.",
            "calculation": ineff["detail"],
        })

    # 7. Unpriced model warning if coverage < 100%
    cov = overview.get("pricingCoverage") or {}
    if cov.get("totalTokenizedRequests", 0) > 0 and cov.get("pricedRequests", 0) < cov["totalTokenizedRequests"]:
        unpriced = cov["totalTokenizedRequests"] - cov["pricedRequests"]
        insights.append({
            "id": "unpriced-models-coverage",
            "category": "data_quality",
            "severity": "medium",
            "title": f"{cov['pricedRequests']:,} of {cov['totalTokenizedRequests']:,} tokenized requests have verified pricing",
            "evidence": f"{unpriced:,} request(s) used unrecognized models and were kept unpriced rather than assigned fallback rates.",
            "metric": f"{(cov['coverageShare'] or 0) * 100:.1f}% priced",
            "baseline": "100% registry coverage",
            "confidence": "observed",
            "link": "/data-quality",
            "recommendation": "Add custom pricing rules in Costs or Data Quality if you want those models valued.",
            "calculation": f"{cov['pricedRequests']:,} / {cov['totalTokenizedRequests']:,} = {(cov['coverageShare'] or 0) * 100:.2f}%",
        })

    # Attach explicit uncertainty & impact basis to every recommendation (never manufacture savings)
    for item in insights:
        item.setdefault("uncertainty", "Derived strictly from locally observed records; excluded metadata-only sources are omitted.")
        item.setdefault("estimatedImpact", "Observational signal only — verify against actual provider invoices before changing plans.")

    return insights

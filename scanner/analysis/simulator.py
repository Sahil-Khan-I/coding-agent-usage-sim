"""Model substitution & routing policy simulator + cost intelligence."""

from __future__ import annotations

from typing import Any, Optional

from scanner.pricing import PricingRegistry
from scanner.storage.sqlite_store import SQLiteStore


def get_cost_intelligence(
    store: SQLiteStore,
    pricing: Optional[PricingRegistry] = None,
    include_simulated: bool = False,
) -> dict[str, Any]:
    reg = pricing or PricingRegistry.load()
    sim_filter = "" if include_simulated else "AND measurement != 'simulated'"
    with store.connect() as con:
        row = con.execute(
            f"""
            SELECT
                CASE WHEN SUM(CASE WHEN actual_usd IS NOT NULL AND COALESCE(provider, '') != 'local' THEN 1 ELSE 0 END) > 0
                     THEN SUM(CASE WHEN COALESCE(provider, '') != 'local' THEN COALESCE(actual_usd, 0.0) ELSE 0.0 END)
                     ELSE NULL END AS actual_usd,
                CASE WHEN COUNT(estimated_usd) > 0 THEN SUM(COALESCE(estimated_usd, 0.0)) ELSE NULL END AS estimated_usd,
                SUM(CASE WHEN provider = 'local' THEN COALESCE(estimated_usd, 0.0) ELSE 0.0 END) AS local_usd,
                SUM(CASE WHEN measurement = 'simulated' THEN COALESCE(estimated_usd, 0.0) ELSE 0.0 END) AS simulated_usd
            FROM events
            WHERE 1=1 {sim_filter}
            """
        ).fetchone()
        subs = [dict(r) for r in con.execute("SELECT * FROM subscriptions ORDER BY monthly_usd DESC").fetchall()]
        custom = [dict(r) for r in con.execute("SELECT * FROM custom_prices ORDER BY model_id").fetchall()]

    sub_total = sum(float(s["monthly_usd"]) for s in subs)
    return {
        "pricingVersion": reg.version,
        "currency": reg.currency,
        "expenditure": {
            "actualBilledUsd": round(float(row["actual_usd"]), 4) if row["actual_usd"] is not None else None,
            "estimatedApiEquivalentUsd": round(float(row["estimated_usd"]), 4) if row["estimated_usd"] is not None else None,
            "subscriptionMonthlyUsd": round(sub_total, 2),
            "localInferenceUsd": round(float(row["local_usd"] or 0.0), 4),
            "simulatedUsd": round(float(row["simulated_usd"] or 0.0), 4),
        },
        "quotaStatus": "unavailable",
        "quotaNote": "Providers do not expose live subscription quota percentages in local logs; displayed as unavailable rather than estimated.",
        "subscriptions": subs,
        "customPrices": custom,
        "registryModels": reg.models,
    }


def simulate_workload_routing(
    store: SQLiteStore,
    *,
    simple_model: str = "gemini-2.5-flash",
    frontier_model: str = "claude-opus-4-6",
    specialized_model: str = "deepseek-v3.2",
    local_model: str = "local-open-weight",
    simple_share: float = 0.45,
    specialized_share: float = 0.15,
    local_share: float = 0.10,
    fallback_rate: float = 0.08,
    retry_rate: float = 0.05,
    cache_hit_override: Optional[float] = None,
    include_simulated: bool = False,
    pricing: Optional[PricingRegistry] = None,
) -> dict[str, Any]:
    reg = pricing or PricingRegistry.load()
    sim_filter = "" if include_simulated else "AND measurement != 'simulated'"
    with store.connect() as con:
        rows = con.execute(
            f"""
            SELECT
                model,
                SUM(COALESCE(input_tokens, 0)) AS inp,
                SUM(COALESCE(output_tokens, 0)) AS out,
                SUM(COALESCE(cache_read_tokens, 0)) AS cr,
                SUM(COALESCE(cache_write_tokens, 0)) AS cw,
                SUM(COALESCE(reasoning_tokens, 0)) AS rs,
                SUM(COALESCE(estimated_usd, 0.0)) AS est_usd,
                COUNT(*) AS requests
            FROM events
            WHERE event_type = 'model_request' {sim_filter}
              AND (input_tokens IS NOT NULL OR output_tokens IS NOT NULL)
            GROUP BY model
            """
        ).fetchall()

    total_inp = sum(int(r["inp"]) for r in rows)
    total_out = sum(int(r["out"]) for r in rows)
    total_cr = sum(int(r["cr"]) for r in rows)
    total_cw = sum(int(r["cw"]) for r in rows)
    total_rs = sum(int(r["rs"]) for r in rows)
    baseline_usd = sum(float(r["est_usd"]) for r in rows)
    total_reqs = sum(int(r["requests"]) for r in rows)

    if cache_hit_override is not None and (total_inp + total_cr) > 0:
        pool = total_inp + total_cr
        eff_cr = int(pool * max(0.0, min(0.98, cache_hit_override)))
        eff_inp = pool - eff_cr
    else:
        eff_cr = total_cr
        eff_inp = total_inp

    # Normalize routing shares
    s_simple = max(0.0, min(1.0, simple_share))
    s_spec = max(0.0, min(1.0 - s_simple, specialized_share))
    s_local = max(0.0, min(1.0 - s_simple - s_spec, local_share))
    s_frontier = max(0.0, 1.0 - s_simple - s_spec - s_local)

    # Apply fallback from routed buckets to frontier and retry multiplier
    retry_mult = 1.0 + max(0.0, min(0.5, retry_rate))
    fb = max(0.0, min(0.5, fallback_rate))

    buckets = [
        ("Simple / light tier", simple_model, s_simple * (1.0 - fb)),
        ("Specialized / open-weight API", specialized_model, s_spec * (1.0 - fb)),
        ("Local inference", local_model, s_local * (1.0 - fb)),
        ("Frontier + fallback", frontier_model, s_frontier + (s_simple + s_spec + s_local) * fb),
    ]

    routed_usd = 0.0
    breakdown = []
    for label, target_model, weight in buckets:
        b_inp = int(eff_inp * weight * retry_mult)
        b_out = int(total_out * weight * retry_mult)
        b_cr = int(eff_cr * weight * retry_mult)
        b_cw = int(total_cw * weight * retry_mult)
        b_rs = int(total_rs * weight * retry_mult)
        usd, _, _ = reg.estimate_usd(
            target_model,
            input_tokens=b_inp,
            output_tokens=b_out,
            cache_read_tokens=b_cr,
            cache_write_tokens=b_cw,
            reasoning_tokens=b_rs,
        )
        routed_usd += usd
        breakdown.append({
            "bucket": label,
            "targetModel": target_model,
            "share": round(weight, 4),
            "tokens": b_inp + b_out + b_cr + b_cw,
            "simulatedUsd": round(usd, 4),
        })

    # Compare all registry models against full observed volume
    what_if_all_models = []
    for m in reg.models:
        usd, _, _ = reg.estimate_usd(
            m["id"],
            input_tokens=eff_inp,
            output_tokens=total_out,
            cache_read_tokens=eff_cr,
            cache_write_tokens=total_cw,
            reasoning_tokens=total_rs,
        )
        what_if_all_models.append({
            "modelId": m["id"],
            "displayName": m["displayName"],
            "provider": m["provider"],
            "tier": m["tier"],
            "simulatedUsd": round(usd, 4),
            "deltaUsd": round(usd - baseline_usd, 4),
        })
    what_if_all_models.sort(key=lambda x: x["simulatedUsd"])

    savings_usd = baseline_usd - routed_usd
    savings_pct = (savings_usd / baseline_usd) if baseline_usd > 0 else 0.0

    return {
        "disclaimer": (
            "Cost simulation replays observed token distributions against alternative model list prices. "
            "It does not establish equivalent task quality, accuracy, or completion success."
        ),
        "pricingVersion": reg.version,
        "observedVolume": {
            "requests": total_reqs,
            "inputTokens": total_inp,
            "outputTokens": total_out,
            "cacheReadTokens": total_cr,
            "cacheWriteTokens": total_cw,
            "baselineEstimatedUsd": round(baseline_usd, 4),
        },
        "policyResult": {
            "simulatedTotalUsd": round(routed_usd, 4),
            "savingsUsd": round(savings_usd, 4),
            "savingsShare": round(savings_pct, 4),
            "buckets": breakdown,
        },
        "whatIfSingleModel": what_if_all_models,
    }

"""Cost intelligence, subscription economics, hybrid model substitution simulator, and local inference economics."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Optional

from scanner.pricing import PricingRegistry
from scanner.storage.sqlite_store import SQLiteStore


def _monthly_usd_for_sub(sub: dict[str, Any], reg: PricingRegistry) -> Decimal:
    base = Decimal(str(sub.get("monthly_usd") or 0))
    cycle = str(sub.get("billing_cycle") or "monthly").lower()
    if cycle == "annual":
        base = base / Decimal("12")
    elif cycle == "quarterly":
        base = base / Decimal("3")
    tax = Decimal(str(sub.get("tax_rate_pct") or 0))
    after_tax = base * (Decimal("1") + tax / Decimal("100"))
    fx = Decimal(str(sub.get("fx_rate_to_usd") or reg.currency_rates.get(str(sub.get("currency") or "USD").upper(), 1.0)))
    return after_tax * fx


def get_cost_intelligence(
    store: SQLiteStore,
    pricing: Optional[PricingRegistry] = None,
    include_simulated: bool = False,
    allocation_method: Optional[str] = None,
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
                SUM(CASE WHEN measurement = 'simulated' THEN COALESCE(estimated_usd, 0.0) ELSE 0.0 END) AS simulated_usd,
                SUM(COALESCE(input_tokens, 0) + COALESCE(output_tokens, 0) + COALESCE(cache_read_tokens, 0) + COALESCE(cache_write_tokens, 0)) AS total_tokens,
                COUNT(DISTINCT session_id) AS total_sessions
            FROM events
            WHERE 1=1 {sim_filter}
            """
        ).fetchone()

        sess_time_row = con.execute(
            f"SELECT SUM(COALESCE(duration_ms, 0)) AS ms FROM sessions WHERE 1=1 {sim_filter}"
        ).fetchone()

        daily_cum_rows = con.execute(
            f"""
            SELECT day_local AS day, SUM(estimated_usd) AS day_usd
            FROM daily_rollups
            WHERE 1=1 {sim_filter}
            GROUP BY day_local
            ORDER BY day_local ASC
            """
        ).fetchall()

        proj_rows = con.execute(
            f"""
            SELECT r.project_id, COALESCE(p.alias, p.label, r.project_id) AS name,
                   SUM(r.input_tokens + r.output_tokens + r.cache_read_tokens) AS tokens,
                   SUM(r.model_requests) AS requests
            FROM daily_rollups r
            LEFT JOIN projects p ON p.project_id = r.project_id
            WHERE r.project_id != '' {sim_filter.replace('measurement', 'r.measurement')}
            GROUP BY r.project_id
            ORDER BY tokens DESC
            """
        ).fetchall()

        subs = [dict(r) for r in con.execute("SELECT * FROM subscriptions ORDER BY monthly_usd DESC").fetchall()]
        custom = [dict(r) for r in con.execute("SELECT * FROM custom_prices ORDER BY model_id").fetchall()]

    sub_total_d = sum((_monthly_usd_for_sub(s, reg) for s in subs), Decimal("0"))
    sub_total = float(round(sub_total_d, 2))

    est_api = float(row["estimated_usd"]) if row["estimated_usd"] is not None else None
    tot_tokens = int(row["total_tokens"] or 0)
    tot_sessions = int(row["total_sessions"] or 0)
    active_hours = float(sess_time_row["ms"] or 0) / 3_600_000.0 if sess_time_row else 0.0

    value_per_dollar = round(est_api / sub_total, 2) if (est_api is not None and sub_total > 0) else None
    eff_per_1m = round((sub_total / tot_tokens) * 1_000_000, 4) if (sub_total > 0 and tot_tokens > 0) else None
    eff_per_sess = round(sub_total / tot_sessions, 2) if (sub_total > 0 and tot_sessions > 0) else None
    eff_per_hr = round(sub_total / active_hours, 2) if (sub_total > 0 and active_hours > 0) else None
    utilization_pct = round((est_api / sub_total) * 100.0, 1) if (est_api is not None and sub_total > 0) else None

    # Cumulative break-even curve
    cum = 0.0
    breakeven_series = []
    breakeven_day = None
    for dr in daily_cum_rows:
        cum += float(dr["day_usd"] or 0.0)
        if breakeven_day is None and sub_total > 0 and cum >= sub_total:
            breakeven_day = dr["day"]
        breakeven_series.append({
            "day": dr["day"],
            "cumulativeApiEquivUsd": round(cum, 2),
            "subscriptionFeeUsd": sub_total,
        })

    # Explicit subscription allocation across projects (only when requested)
    method = allocation_method or (subs[0].get("allocation_method") if subs else "none") or "none"
    allocations: list[dict[str, Any]] = []
    if method != "none" and sub_total > 0 and proj_rows:
        tot_p_tok = sum(int(p["tokens"]) for p in proj_rows) or 1
        tot_p_req = sum(int(p["requests"]) for p in proj_rows) or 1
        n_proj = len(proj_rows)
        for p in proj_rows:
            if method == "proportional_tokens":
                share = int(p["tokens"]) / tot_p_tok
            elif method == "proportional_requests":
                share = int(p["requests"]) / tot_p_req
            else:
                share = 1.0 / n_proj
            allocations.append({
                "projectId": p["project_id"],
                "name": p["name"],
                "share": round(share, 4),
                "allocatedUsd": round(sub_total * share, 2),
                "note": f"Explicitly allocated ({method}); not request-level billing.",
            })

    formatted_subs = []
    for s in subs:
        eff_usd = float(round(_monthly_usd_for_sub(s, reg), 2))
        formatted_subs.append({**s, "effectiveMonthlyUsd": eff_usd})

    return {
        "pricingVersion": reg.version,
        "currency": reg.currency,
        "expenditure": {
            "actualBilledUsd": round(float(row["actual_usd"]), 4) if row["actual_usd"] is not None else None,
            "estimatedApiEquivalentUsd": round(est_api, 4) if est_api is not None else None,
            "subscriptionMonthlyUsd": sub_total,
            "localInferenceUsd": round(float(row["local_usd"] or 0.0), 4),
            "simulatedUsd": round(float(row["simulated_usd"] or 0.0), 4),
        },
        "subscriptionEconomics": {
            "monthlyExpenditureUsd": sub_total,
            "apiEquivalentValueUsd": round(est_api, 2) if est_api is not None else None,
            "valuePerSubscriptionDollar": value_per_dollar,
            "effectiveCostPer1MTokensUsd": eff_per_1m,
            "effectiveCostPerSessionUsd": eff_per_sess,
            "effectiveCostPerActiveHourUsd": eff_per_hr,
            "utilizationPct": utilization_pct,
            "breakEvenDay": breakeven_day,
            "breakEvenSeries": breakeven_series,
            "allocationMethod": method,
            "allocations": allocations,
        },
        "quotaStatus": "unavailable",
        "quotaNote": "Providers do not expose live subscription quota percentages in local logs; displayed as unavailable rather than estimated.",
        "subscriptions": formatted_subs,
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
    simple_share: float = 0.60,
    specialized_share: float = 0.25,
    local_share: float = 0.0,
    migrated_share: float = 1.0,
    output_variation: float = 0.0,
    fallback_rate: float = 0.08,
    retry_rate: float = 0.05,
    usage_growth: float = 0.0,
    cache_hit_override: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    agent_id: Optional[str] = None,
    project_id: Optional[str] = None,
    include_simulated: bool = False,
    pricing: Optional[PricingRegistry] = None,
) -> dict[str, Any]:
    reg = pricing or PricingRegistry.load()
    clauses = ["event_type = 'model_request'", "(input_tokens IS NOT NULL OR output_tokens IS NOT NULL)"]
    params: list[Any] = []
    if not include_simulated:
        clauses.append("measurement != 'simulated'")
    if date_from:
        clauses.append("day_local >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("day_local <= ?")
        params.append(date_to)
    if agent_id:
        clauses.append("agent_id = ?")
        params.append(agent_id)
    if project_id:
        clauses.append("project_id = ?")
        params.append(project_id)
    where = "WHERE " + " AND ".join(clauses)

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
                MAX(COALESCE(input_tokens, 0) + COALESCE(cache_read_tokens, 0)) AS max_ctx,
                COUNT(*) AS requests
            FROM events
            {where}
            GROUP BY model
            """,
            params,
        ).fetchall()
        evals = {r["model_id"]: dict(r) for r in con.execute("SELECT * FROM model_evaluations").fetchall()}

    total_inp = sum(int(r["inp"]) for r in rows if (r["est_usd"] or 0) > 0)
    total_out = sum(int(r["out"]) for r in rows if (r["est_usd"] or 0) > 0)
    total_cr = sum(int(r["cr"]) for r in rows if (r["est_usd"] or 0) > 0)
    total_cw = sum(int(r["cw"]) for r in rows if (r["est_usd"] or 0) > 0)
    total_rs = sum(int(r["rs"]) for r in rows if (r["est_usd"] or 0) > 0)
    baseline_usd = sum(float(r["est_usd"]) for r in rows)
    total_reqs = sum(int(r["requests"]) for r in rows if (r["est_usd"] or 0) > 0)
    if total_reqs == 0:
        total_inp = sum(int(r["inp"]) for r in rows)
        total_out = sum(int(r["out"]) for r in rows)
        total_cr = sum(int(r["cr"]) for r in rows)
        total_cw = sum(int(r["cw"]) for r in rows)
        total_rs = sum(int(r["rs"]) for r in rows)
        total_reqs = sum(int(r["requests"]) for r in rows)
    max_observed_ctx = max((int(r["max_ctx"] or 0) for r in rows), default=0)

    growth_mult = 1.0 + max(-0.5, min(3.0, usage_growth))
    out_mult = 1.0 + max(-0.5, min(2.0, output_variation))
    mig = max(0.0, min(1.0, migrated_share))

    scaled_inp = int(total_inp * growth_mult)
    scaled_out = int(total_out * growth_mult * out_mult)
    scaled_cr = int(total_cr * growth_mult)
    scaled_cw = int(total_cw * growth_mult)
    scaled_rs = int(total_rs * growth_mult)

    if cache_hit_override is not None and (scaled_inp + scaled_cr) > 0:
        pool = scaled_inp + scaled_cr
        eff_cr = int(pool * max(0.0, min(0.98, cache_hit_override)))
        eff_inp = pool - eff_cr
    else:
        eff_cr = scaled_cr
        eff_inp = scaled_inp

    s_simple = max(0.0, min(1.0, simple_share))
    s_spec = max(0.0, min(1.0 - s_simple, specialized_share))
    s_local = max(0.0, min(1.0 - s_simple - s_spec, local_share))
    s_frontier = max(0.0, 1.0 - s_simple - s_spec - s_local)

    retry_mult = 1.0 + max(0.0, min(0.5, retry_rate))
    fb = max(0.0, min(0.5, fallback_rate))

    buckets = [
        ("Simple / light tier", simple_model, s_simple * (1.0 - fb) * mig),
        ("Specialized open-weight", specialized_model, s_spec * (1.0 - fb) * mig),
        ("Local inference", local_model, s_local * (1.0 - fb) * mig),
        ("Frontier + escalation", frontier_model, (s_frontier + (s_simple + s_spec + s_local) * fb) * mig),
    ]

    routed_usd = baseline_usd * (1.0 - mig) * growth_mult
    breakdown = []
    warnings: list[str] = []

    if mig < 1.0:
        breakdown.append({
            "bucket": "Unmigrated existing workload",
            "targetModel": "observed_mix",
            "share": round(1.0 - mig, 4),
            "tokens": int((scaled_inp + scaled_out + scaled_cr + scaled_cw) * (1.0 - mig)),
            "inputUsd": 0.0,
            "outputUsd": 0.0,
            "simulatedUsd": round(baseline_usd * (1.0 - mig) * growth_mult, 4),
            "contextCompatible": True,
        })

    for label, target_model, weight in buckets:
        b_inp = int(eff_inp * weight * retry_mult)
        b_out = int(scaled_out * weight * retry_mult)
        b_cr = int(eff_cr * weight * retry_mult)
        b_cw = int(scaled_cw * weight * retry_mult)
        b_rs = int(scaled_rs * weight * retry_mult)
        calc = reg.calculate(
            target_model,
            input_tokens=b_inp,
            output_tokens=b_out,
            cache_read_tokens=b_cr,
            cache_write_tokens=b_cw,
            reasoning_tokens=b_rs,
        )
        usd = calc.estimated_usd or 0.0
        routed_usd += usd

        spec, _, _ = reg.resolve(target_model)
        ctx_win = int(spec.get("contextWindow") or 128000) if spec else 128000
        ctx_ok = max_observed_ctx <= ctx_win
        if not ctx_ok and weight > 0:
            warnings.append(
                f"Observed max request context ({max_observed_ctx:,}) exceeds {target_model} context window ({ctx_win:,})."
            )

        p_in = Decimal(calc.rates_per_1m.get("input", "0"))
        p_out = Decimal(calc.rates_per_1m.get("output", "0"))
        in_usd = float((Decimal(b_inp) * p_in) / Decimal("1000000"))
        out_usd = float((Decimal(b_out) * p_out) / Decimal("1000000"))

        breakdown.append({
            "bucket": label,
            "targetModel": target_model,
            "share": round(weight, 4),
            "tokens": b_inp + b_out + b_cr + b_cw,
            "inputUsd": round(in_usd, 4),
            "outputUsd": round(out_usd, 4),
            "simulatedUsd": round(usd, 4),
            "contextCompatible": ctx_ok,
        })

    what_if_all_models = []
    for m in reg.models:
        if m.get("pricingAvailability") == "dynamic_actual_only":
            continue
        calc = reg.calculate(
            m["id"],
            input_tokens=eff_inp,
            output_tokens=scaled_out,
            cache_read_tokens=eff_cr,
            cache_write_tokens=scaled_cw,
            reasoning_tokens=scaled_rs,
        )
        usd = calc.estimated_usd or 0.0
        ctx_win = int(m.get("contextWindow") or 128000)
        ev_info = evals.get(m["id"])
        success_rate = float(ev_info["task_success_rate"]) if ev_info else None
        cost_per_success = None
        if success_rate and success_rate > 0 and total_reqs > 0:
            cost_per_success = round((usd / total_reqs) / success_rate, 4)

        what_if_all_models.append({
            "modelId": m["id"],
            "displayName": m["displayName"],
            "provider": m["provider"],
            "tier": m["tier"],
            "contextWindow": ctx_win,
            "contextCompatible": max_observed_ctx <= ctx_win,
            "simulatedUsd": round(usd, 4),
            "deltaUsd": round(usd - baseline_usd, 4),
            "taskSuccessRate": success_rate,
            "costPerSuccessfulTaskUsd": cost_per_success,
        })
    what_if_all_models.sort(key=lambda x: x["simulatedUsd"])

    savings_usd = baseline_usd - routed_usd
    savings_pct = (savings_usd / baseline_usd) if baseline_usd > 0 else 0.0

    return {
        "disclaimer": (
            "Cost simulation replays observed token distributions against alternative model list prices. "
            "Cheaper models do not guarantee equivalent code quality, tool accuracy, or task completion."
        ),
        "pricingVersion": reg.version,
        "observedVolume": {
            "requests": total_reqs,
            "inputTokens": total_inp,
            "outputTokens": total_out,
            "cacheReadTokens": total_cr,
            "cacheWriteTokens": total_cw,
            "maxObservedContext": max_observed_ctx,
            "baselineEstimatedUsd": round(baseline_usd, 4),
        },
        "policyResult": {
            "simulatedTotalUsd": round(routed_usd, 4),
            "savingsUsd": round(savings_usd, 4),
            "savingsShare": round(savings_pct, 4),
            "buckets": breakdown,
            "contextWarnings": warnings,
        },
        "whatIfSingleModel": what_if_all_models,
        "evaluations": list(evals.values()),
    }


def compute_local_cloud_economics(
    *,
    server_name: str = "Ollama",
    hardware_mode: str = "existing_hardware",  # existing_hardware | dedicated_purchase | rented_gpu
    hardware_purchase_usd: float = 3999.0,
    depreciation_months: int = 36,
    electricity_usd_per_kwh: float = 0.16,
    system_watts: float = 140.0,
    gpu_rental_usd_per_hr: float = 0.0,
    measured_input_tps: Optional[float] = None,
    measured_output_tps: Optional[float] = None,
    utilization_hours_per_day: float = 6.0,
    maintenance_monthly_usd: float = 0.0,
    hosting_monthly_usd: float = 0.0,
    monthly_input_tokens: int = 10_000_000,
    monthly_output_tokens: int = 1_500_000,
    cloud_reference_usd_per_month: float = 150.0,
) -> dict[str, Any]:
    d_watts = Decimal(str(max(0.0, system_watts)))
    d_hrs_day = Decimal(str(max(0.0, utilization_hours_per_day)))
    d_kwh = Decimal(str(max(0.0, electricity_usd_per_kwh)))
    monthly_hours = d_hrs_day * Decimal("30")
    monthly_elec = (d_watts / Decimal("1000")) * monthly_hours * d_kwh

    if hardware_mode == "dedicated_purchase" and depreciation_months > 0:
        monthly_hw = Decimal(str(hardware_purchase_usd)) / Decimal(str(depreciation_months))
    elif hardware_mode == "rented_gpu":
        monthly_hw = Decimal(str(gpu_rental_usd_per_hr)) * monthly_hours
    else:
        monthly_hw = Decimal("0")

    monthly_ops = Decimal(str(maintenance_monthly_usd)) + Decimal(str(hosting_monthly_usd))
    monthly_total = monthly_elec + monthly_hw + monthly_ops
    annual_total = monthly_total * Decimal("12")

    cost_per_hr = (monthly_total / monthly_hours) if monthly_hours > 0 else Decimal("0")
    total_tokens = max(0, monthly_input_tokens + monthly_output_tokens)
    cost_per_1m = (monthly_total / Decimal(total_tokens)) * Decimal("1000000") if total_tokens > 0 else None

    # Hardware payback period vs cloud API
    net_monthly_vs_cloud = Decimal(str(cloud_reference_usd_per_month)) - (monthly_elec + monthly_ops)
    payback_months = None
    if hardware_mode == "dedicated_purchase" and hardware_purchase_usd > 0 and net_monthly_vs_cloud > 0:
        payback_months = float(round(Decimal(str(hardware_purchase_usd)) / net_monthly_vs_cloud, 1))

    # Break-even curve across token scale (1M .. 100M monthly tokens)
    eff_cloud_per_1m = (
        (Decimal(str(cloud_reference_usd_per_month)) / Decimal(total_tokens)) * Decimal("1000000")
        if total_tokens > 0
        else Decimal("5.0")
    )
    curve = []
    for m_millions in (1, 5, 10, 25, 50, 75, 100):
        curve.append({
            "monthlyTokensMillions": m_millions,
            "localOwnershipUsd": float(round(monthly_total, 2)),
            "cloudApiUsd": float(round(eff_cloud_per_1m * Decimal(m_millions), 2)),
        })

    return {
        "serverName": server_name,
        "hardwareMode": hardware_mode,
        "throughputMeasured": measured_input_tps is not None or measured_output_tps is not None,
        "measuredInputTps": measured_input_tps,
        "measuredOutputTps": measured_output_tps,
        "monthlyElectricityUsd": float(round(monthly_elec, 2)),
        "monthlyHardwareDepreciationUsd": float(round(monthly_hw, 2)),
        "monthlyMaintenanceAndHostingUsd": float(round(monthly_ops, 2)),
        "monthlyOwnershipUsd": float(round(monthly_total, 2)),
        "annualExpenditureUsd": float(round(annual_total, 2)),
        "costPerInferenceHourUsd": float(round(cost_per_hr, 4)),
        "costPer1MTokensUsd": float(round(cost_per_1m, 4)) if cost_per_1m is not None else None,
        "paybackMonths": payback_months,
        "monthlySavingsVsCloudUsd": float(round(Decimal(str(cloud_reference_usd_per_month)) - monthly_total, 2)),
        "breakEvenCurve": curve,
    }

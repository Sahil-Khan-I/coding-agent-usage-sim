"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { Plus, Trash2, RefreshCw, Upload } from "lucide-react";
import { formatUsd } from "@agentscope/analytics";
import { apiDelete, apiGet, apiPost } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";
import { EChart } from "@/components/EChart";

interface CostsResponse {
  pricingVersion: string;
  currency: string;
  expenditure: {
    actualBilledUsd: number | null;
    estimatedApiEquivalentUsd: number | null;
    subscriptionMonthlyUsd: number;
    localInferenceUsd: number;
    simulatedUsd: number;
  };
  subscriptionEconomics: {
    monthlyExpenditureUsd: number;
    apiEquivalentValueUsd: number | null;
    valuePerSubscriptionDollar: number | null;
    effectiveCostPer1MTokensUsd: number | null;
    effectiveCostPerSessionUsd: number | null;
    effectiveCostPerActiveHourUsd: number | null;
    utilizationPct: number | null;
    breakEvenDay: string | null;
    breakEvenSeries: Array<{ day: string; cumulativeApiEquivUsd: number; subscriptionFeeUsd: number }>;
    allocationMethod: string;
    allocations: Array<{ projectId: string; name: string; share: number; allocatedUsd: number; note: string }>;
  };
  quotaStatus: string;
  quotaNote: string;
  subscriptions: Array<{
    id: string;
    provider: string;
    plan_name: string;
    monthly_usd: number;
    billing_cycle: string;
    currency: string;
    tax_rate_pct: number;
    effectiveMonthlyUsd: number;
  }>;
  registryModels: Array<{
    id: string;
    provider: string;
    displayName: string;
    tier: string;
    inputPer1M: number;
    outputPer1M: number;
    cacheReadPer1M: number;
    source: string;
    officialSourceUrl?: string;
    effectiveDate: string;
    lastVerifiedDate?: string;
  }>;
}

export default function CostsPage() {
  const { filters } = useGlobalFilters();
  const [data, setData] = useState<CostsResponse | null>(null);
  const [waterfall, setWaterfall] = useState<{
    categories: Array<{ key: string; label: string; usd: number }>;
    coverage: { requestCoverageShare: number | null; tokenCoverageShare: number | null; pricedRequests: number; tokenizedRequests: number };
  } | null>(null);
  const [econ, setEcon] = useState<{
    summary: { avgDailyApiUsd: number; forecast30dApiUsd: number };
    billingBlocks: {
      blockHours: number;
      totalBlocks: number;
      blocks: Array<{ id: string; startTime: string; requests: number; totalTokens: number; estimatedUsd: number; burnRateUsdPerHr: number; isActive: boolean; remainingMinutes: number; models: string[] }>;
    };
  } | null>(null);
  const [allocMethod, setAllocMethod] = useState("none");

  const [planProvider, setPlanProvider] = useState("openai");
  const [planName, setPlanName] = useState("ChatGPT Plus");
  const [planAmt, setPlanAmt] = useState("20");
  const [planCycle, setPlanCycle] = useState("monthly");
  const [planCurrency, setPlanCurrency] = useState("USD");
  const [planTax, setPlanTax] = useState("0");

  // Custom price override
  const [cpModel, setCpModel] = useState("");
  const [cpProvider, setCpProvider] = useState("openai");
  const [cpIn, setCpIn] = useState("2.5");
  const [cpOut, setCpOut] = useState("15.0");
  const [cpCache, setCpCache] = useState("0.25");
  const [repriceMsg, setRepriceMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    const sp = new URLSearchParams();
    if (filters.includeSimulated) sp.set("includeSimulated", "true");
    if (allocMethod !== "none") sp.set("allocationMethod", allocMethod);
    const res = await apiGet<CostsResponse>(`/api/costs?${sp.toString()}`);
    setData(res);
    apiGet<typeof waterfall>(`/api/costs/waterfall${filters.includeSimulated ? "?includeSimulated=true" : ""}`)
      .then(setWaterfall)
      .catch(() => {});
    apiGet<typeof econ>(`/api/economics${filters.includeSimulated ? "?includeSimulated=true" : ""}`)
      .then(setEcon)
      .catch(() => {});
  }, [filters.includeSimulated, allocMethod]);

  useEffect(() => {
    load();
  }, [load]);

  const addSubscription = async (e: React.FormEvent) => {
    e.preventDefault();
    const id = `${planProvider}_${planName}_${planCycle}`.toLowerCase().replace(/[^a-z0-9]+/g, "_");
    await apiPost("/api/costs/subscriptions", {
      id,
      provider: planProvider,
      planName,
      monthlyUsd: Number(planAmt) || 0,
      billingCycle: planCycle,
      currency: planCurrency,
      taxRatePct: Number(planTax) || 0,
      allocationMethod: allocMethod,
    });
    load();
  };

  const removeSub = async (id: string) => {
    await apiDelete(`/api/costs/subscriptions/${encodeURIComponent(id)}`);
    load();
  };

  const addCustomPrice = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cpModel.trim()) return;
    await apiPost("/api/costs/custom-prices", {
      modelId: cpModel.trim().toLowerCase(),
      provider: cpProvider.trim() || "other",
      inputPer1M: Number(cpIn) || 0,
      outputPer1M: Number(cpOut) || 0,
      cacheReadPer1M: Number(cpCache) || 0,
    });
    setCpModel("");
    const res = await apiPost<{ repriced: number; unpriced: number }>("/api/pricing/reprice");
    setRepriceMsg(`Saved & repriced ${res.repriced} events (${res.unpriced} unpriced).`);
    load();
  };

  const handleImportPricingJson = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text()) as { models?: Array<Record<string, unknown>> };
      if (Array.isArray(parsed.models)) {
        const items = parsed.models.map((m) => ({
          modelId: String(m.id || m.modelId || ""),
          provider: String(m.provider || "other"),
          inputPer1M: Number(m.inputPer1M || 0),
          outputPer1M: Number(m.outputPer1M || 0),
          cacheReadPer1M: Number(m.cacheReadPer1M || 0),
          cacheWritePer1M: Number(m.cacheWritePer1M || 0),
        })).filter((m) => m.modelId);
        await apiPost("/api/pricing/import", { models: items });
        const rep = await apiPost<{ repriced: number }>("/api/pricing/reprice");
        setRepriceMsg(`Imported ${items.length} model rates & repriced ${rep.repriced} events.`);
        load();
      }
    } catch {
      setRepriceMsg("Failed to parse pricing JSON.");
    }
  };

  const handleReprice = async () => {
    const rep = await apiPost<{ repriced: number; unpriced: number }>("/api/pricing/reprice");
    setRepriceMsg(`Re-evaluated ${rep.repriced} events (${rep.unpriced} unpriced unknown models).`);
    load();
  };

  const breakEvenOption = useMemo<EChartsOption>(() => {
    const series = data?.subscriptionEconomics.breakEvenSeries || [];
    return {
      tooltip: { trigger: "axis" },
      legend: { top: 0, textStyle: { color: "var(--chart-label)", fontSize: 11 } },
      grid: { left: 52, right: 16, top: 30, bottom: 26 },
      xAxis: { type: "category", data: series.map((s) => s.day), axisLabel: { color: "var(--chart-label)", fontSize: 10 } },
      yAxis: { type: "value", axisLabel: { formatter: "${value}", color: "var(--chart-label)", fontSize: 10 }, splitLine: { lineStyle: { color: "var(--chart-grid)", type: "dashed" } } },
      series: [
        {
          name: "Cumulative API-equivalent",
          type: "line",
          smooth: true,
          data: series.map((s) => s.cumulativeApiEquivUsd),
          itemStyle: { color: "#1f5c3a" },
          areaStyle: { color: "rgba(31,92,58,0.1)" },
        },
        {
          name: "Subscription fee",
          type: "line",
          symbol: "none",
          lineStyle: { type: "dashed", color: "#7a5ac8" },
          data: series.map((s) => s.subscriptionFeeUsd),
        },
      ],
    };
  }, [data]);

  const exp = data?.expenditure;
  const subE = data?.subscriptionEconomics;

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Subscriptions, Costs &amp; Pricing Registry</h1>
          <p className="text-sm text-[var(--ink-muted)] mt-1">
            Five strictly separated financial metrics. API-equivalent value never inflates subscription spend.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <label className="btn-tactile text-xs cursor-pointer">
            <Upload className="w-3.5 h-3.5" />
            Import Pricing JSON
            <input type="file" accept=".json" onChange={handleImportPricingJson} className="hidden" />
          </label>
          <button type="button" onClick={handleReprice} className="btn-tactile text-xs">
            <RefreshCw className="w-3.5 h-3.5" />
            Re-evaluate Stored Events
          </button>
        </div>
      </div>

      {repriceMsg && (
        <div className="mb-4 px-4 py-2 rounded-lg bg-[var(--sage)] text-[var(--sage-ink)] text-xs font-medium">
          {repriceMsg}
        </div>
      )}

      {/* Five distinct expenditure categories */}
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 mb-6">
        {[
          { label: "1. Actual Billed", val: formatUsd(exp?.actualBilledUsd), note: "Direct billing logs only", pill: "pill-sage" },
          { label: "2. API-Equivalent", val: formatUsd(exp?.estimatedApiEquivalentUsd), note: `Registry v${data?.pricingVersion || "—"}`, pill: "pill-sky" },
          { label: "3. Subscriptions", val: exp ? `$${exp.subscriptionMonthlyUsd.toFixed(2)}/mo` : "—", note: "Tax & FX adjusted", pill: "pill-lavender" },
          { label: "4. Local Inference", val: exp ? `$${exp.localInferenceUsd.toFixed(2)}` : "—", note: "API fee ($0); see Local vs Cloud", pill: "pill-sage" },
          { label: "5. Simulated", val: exp ? `$${exp.simulatedUsd.toFixed(2)}` : "—", note: "Hypothetical / demo only", pill: "pill-butter" },
        ].map((c) => (
          <div key={c.label} className="panel-surface p-4">
            <span className={`pastel-pill ${c.pill}`}>{c.label}</span>
            <div className="mt-2 text-2xl font-semibold num-tabular">{c.val}</div>
            <div className="mt-1 text-xs text-[var(--ink-faint)]">{c.note}</div>
          </div>
        ))}
      </section>

      {waterfall && (
        <section className="panel-surface p-5 mb-6">
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div>
              <h2 className="text-base font-semibold">Cost Category Waterfall &amp; Coverage</h2>
              <p className="text-xs text-[var(--ink-muted)]">
                Request pricing coverage: {waterfall.coverage.requestCoverageShare == null ? "—" : `${(waterfall.coverage.requestCoverageShare * 100).toFixed(1)}%`}
                {" · "}Token-weighted coverage: {waterfall.coverage.tokenCoverageShare == null ? "—" : `${(waterfall.coverage.tokenCoverageShare * 100).toFixed(1)}%`}
              </p>
            </div>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
            {waterfall.categories.map((cat) => (
              <div key={cat.key} className="panel-subtle p-3">
                <div className="text-[10px] uppercase font-semibold text-[var(--ink-faint)]">{cat.label}</div>
                <div className="text-lg font-semibold num-tabular mt-1">
                  {waterfall.coverage.pricedRequests === 0 ? "Unpriced" : `$${cat.usd.toFixed(2)}`}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Subscription Economics + Break-even Chart */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
        <section className="lg:col-span-5 panel-surface p-5 space-y-4">
          <div>
            <h2 className="text-base font-semibold">Configure Subscriptions</h2>
            <p className="text-xs text-[var(--ink-muted)] mt-0.5">
              Quota status: <strong>{data?.quotaStatus || "unavailable"}</strong> — {data?.quotaNote}
            </p>
          </div>

          <form onSubmit={addSubscription} className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
            <input value={planProvider} onChange={(e) => setPlanProvider(e.target.value)} placeholder="Provider" className="px-2.5 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            <input value={planName} onChange={(e) => setPlanName(e.target.value)} placeholder="Plan name" className="px-2.5 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            <input type="number" step="0.01" value={planAmt} onChange={(e) => setPlanAmt(e.target.value)} placeholder="Amount" className="px-2.5 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            <select value={planCycle} onChange={(e) => setPlanCycle(e.target.value)} className="px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
              <option value="monthly">Monthly</option>
              <option value="quarterly">Quarterly</option>
              <option value="annual">Annual</option>
            </select>
            <select value={planCurrency} onChange={(e) => setPlanCurrency(e.target.value)} className="px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
              <option value="USD">USD</option>
              <option value="EUR">EUR</option>
              <option value="GBP">GBP</option>
              <option value="INR">INR</option>
              <option value="CAD">CAD</option>
            </select>
            <div className="flex gap-1">
              <input type="number" step="0.1" value={planTax} onChange={(e) => setPlanTax(e.target.value)} placeholder="Tax %" className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
              <button type="submit" className="btn-tactile btn-tactile-primary px-2.5" aria-label="Add subscription">
                <Plus className="w-3.5 h-3.5" />
              </button>
            </div>
          </form>

          <div className="space-y-2">
            {(data?.subscriptions || []).map((s) => (
              <div key={s.id} className="flex items-center justify-between p-2.5 rounded-lg bg-[var(--surface-inset)] text-xs">
                <div>
                  <div className="font-semibold">{s.plan_name}</div>
                  <div className="text-[var(--ink-muted)] capitalize">
                    {s.provider} · {s.billing_cycle} · {s.currency} {s.monthly_usd} (+{s.tax_rate_pct}% tax)
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  <span className="font-mono-tech font-semibold">${s.effectiveMonthlyUsd.toFixed(2)}/mo</span>
                  <button type="button" onClick={() => removeSub(s.id)} className="text-[var(--ink-faint)] hover:text-[var(--danger)] cursor-pointer">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>

          <div className="pt-3 border-t border-[var(--border)] text-xs">
            <label className="block space-y-1">
              <span className="text-[var(--ink-muted)] font-medium">Project Allocation Method (explicit model only)</span>
              <select value={allocMethod} onChange={(e) => setAllocMethod(e.target.value)} className="w-full px-2.5 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                <option value="none">Do not allocate subscriptions to projects</option>
                <option value="proportional_tokens">Proportional by observed tokens</option>
                <option value="proportional_requests">Proportional by model requests</option>
                <option value="equal_sessions">Equal across active projects</option>
              </select>
            </label>
          </div>
        </section>

        <section className="lg:col-span-7 panel-surface p-5">
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mb-4 pb-4 border-b border-[var(--border)] text-xs">
            <div>
              <div className="text-[var(--ink-muted)]">Value per $1 Subscribed</div>
              <div className="text-lg font-semibold num-tabular">{subE?.valuePerSubscriptionDollar !== null && subE?.valuePerSubscriptionDollar !== undefined ? `${subE.valuePerSubscriptionDollar}x` : "—"}</div>
            </div>
            <div>
              <div className="text-[var(--ink-muted)]">Effective / 1M Tokens</div>
              <div className="text-lg font-semibold num-tabular">{subE?.effectiveCostPer1MTokensUsd !== null && subE?.effectiveCostPer1MTokensUsd !== undefined ? `$${subE.effectiveCostPer1MTokensUsd.toFixed(3)}` : "—"}</div>
            </div>
            <div>
              <div className="text-[var(--ink-muted)]">Effective / Session · Hour</div>
              <div className="text-lg font-semibold num-tabular">
                {subE?.effectiveCostPerSessionUsd !== null && subE?.effectiveCostPerSessionUsd !== undefined ? `$${subE.effectiveCostPerSessionUsd.toFixed(2)}` : "—"} ·{" "}
                {subE?.effectiveCostPerActiveHourUsd !== null && subE?.effectiveCostPerActiveHourUsd !== undefined ? `$${subE.effectiveCostPerActiveHourUsd.toFixed(2)}/h` : "—"}
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between mb-2">
            <h3 className="text-sm font-semibold">Subscription Break-Even Trajectory</h3>
            <span className="text-xs text-[var(--ink-muted)]">
              {subE?.breakEvenDay ? `Break-even reached ${subE.breakEvenDay}` : "Add a subscription to plot break-even"}
            </span>
          </div>
          <EChart option={breakEvenOption} height={220} />

          {subE && subE.allocations.length > 0 && (
            <div className="mt-4 pt-3 border-t border-[var(--border)]">
              <div className="text-xs font-semibold mb-2">Explicit Project Allocation (informational only — not actual billing)</div>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
                {subE.allocations.slice(0, 6).map((a) => (
                  <div key={a.projectId} className="p-2 rounded bg-[var(--surface-inset)]">
                    <div className="font-medium truncate">{a.name}</div>
                    <div className="font-mono-tech text-[var(--ink-muted)]">${a.allocatedUsd.toFixed(2)} ({(a.share * 100).toFixed(1)}%)</div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>
      </div>

      {/* Rolling 5-Hour Billing Blocks & 30-Day Forecast (ccusage-style) */}
      {econ && (
        <section className="panel-surface p-5 mb-6">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
            <div>
              <h2 className="text-base font-semibold">Rolling {econ.billingBlocks.blockHours}-Hour Billing Blocks &amp; Burn Rate</h2>
              <p className="text-xs text-[var(--ink-muted)]">
                Avg daily API-equiv: <strong className="font-mono-tech">{formatUsd(econ.summary.avgDailyApiUsd)}</strong> · Projected 30d run rate: <strong className="font-mono-tech">{formatUsd(econ.summary.forecast30dApiUsd)}</strong> · {econ.billingBlocks.totalBlocks} blocks observed
              </p>
            </div>
          </div>
          <div className="overflow-x-auto max-h-64 overflow-y-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
                  <th className="pb-2 pr-3 font-medium">Window Start (UTC)</th>
                  <th className="pb-2 px-2 font-medium text-right">Requests</th>
                  <th className="pb-2 px-2 font-medium text-right">Tokens</th>
                  <th className="pb-2 px-2 font-medium text-right">API-Equiv</th>
                  <th className="pb-2 px-2 font-medium text-right">Burn Rate</th>
                  <th className="pb-2 pl-3 font-medium">Models</th>
                </tr>
              </thead>
              <tbody>
                {econ.billingBlocks.blocks.map((b) => (
                  <tr key={b.id} className="border-b border-[var(--border)] last:border-0">
                    <td className="py-1.5 pr-3 font-mono-tech whitespace-nowrap">
                      {b.startTime.slice(0, 16).replace("T", " ")}
                      {b.isActive && <span className="ml-2 pastel-pill pill-sage">active · {b.remainingMinutes}m left</span>}
                    </td>
                    <td className="py-1.5 px-2 text-right num-tabular">{b.requests.toLocaleString()}</td>
                    <td className="py-1.5 px-2 text-right num-tabular">{b.totalTokens.toLocaleString()}</td>
                    <td className="py-1.5 px-2 text-right num-tabular font-semibold">{formatUsd(b.estimatedUsd)}</td>
                    <td className="py-1.5 px-2 text-right num-tabular">${b.burnRateUsdPerHr.toFixed(2)}/hr</td>
                    <td className="py-1.5 pl-3 font-mono-tech text-[var(--ink-muted)] truncate max-w-[200px]">{b.models.join(", ") || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Pricing Registry & Custom Override */}
      <section className="panel-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <div>
            <h2 className="text-base font-semibold">Versioned Pricing Registry (v{data?.pricingVersion || "—"})</h2>
            <p className="text-xs text-[var(--ink-muted)]">
              Unknown models never silently fall back to another model. Add custom prices below to value unrecognized models.
            </p>
          </div>
          <form onSubmit={addCustomPrice} className="flex flex-wrap gap-1.5 text-xs">
            <input value={cpModel} onChange={(e) => setCpModel(e.target.value)} placeholder="Custom model ID (e.g. gpt-6.2-sol)" className="px-2.5 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)] w-48" />
            <input value={cpProvider} onChange={(e) => setCpProvider(e.target.value)} placeholder="Provider" className="px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)] w-24" />
            <input type="number" step="0.01" value={cpIn} onChange={(e) => setCpIn(e.target.value)} placeholder="In $/1M" className="px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)] w-20" />
            <input type="number" step="0.01" value={cpOut} onChange={(e) => setCpOut(e.target.value)} placeholder="Out $/1M" className="px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)] w-20" />
            <input type="number" step="0.01" value={cpCache} onChange={(e) => setCpCache(e.target.value)} placeholder="Cache $/1M" className="px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)] w-20" />
            <button type="submit" className="btn-tactile btn-tactile-primary text-xs">Save &amp; Reprice</button>
          </form>
        </div>

        <div className="overflow-x-auto max-h-80 overflow-y-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
                <th className="pb-2 pr-3 font-medium">Model</th>
                <th className="pb-2 px-2.5 font-medium">Provider</th>
                <th className="pb-2 px-2.5 font-medium text-right">In</th>
                <th className="pb-2 px-2.5 font-medium text-right">Out</th>
                <th className="pb-2 px-2.5 font-medium text-right whitespace-nowrap">Cache R</th>
                <th className="pb-2 pl-3 font-medium">Source &amp; Verified Date</th>
              </tr>
            </thead>
            <tbody>
              {(data?.registryModels || []).map((m) => (
                <tr key={m.id} className="border-b border-[var(--border)] last:border-0">
                  <td className="py-2 pr-3 font-mono-tech font-medium whitespace-nowrap">{m.id}</td>
                  <td className="py-2 px-2.5 capitalize">{m.provider}</td>
                  <td className="py-2 px-2.5 text-right num-tabular">${m.inputPer1M.toFixed(2)}</td>
                  <td className="py-2 px-2.5 text-right num-tabular">${m.outputPer1M.toFixed(2)}</td>
                  <td className="py-2 px-2.5 text-right num-tabular">${m.cacheReadPer1M.toFixed(3)}</td>
                  <td className="py-2 pl-3 text-[var(--ink-muted)]">
                    {m.officialSourceUrl ? (
                      <a href={m.officialSourceUrl} target="_blank" rel="noreferrer" className="underline hover:text-[var(--ink)]">
                        {m.source}
                      </a>
                    ) : (
                      m.source
                    )}{" "}
                    · eff {m.effectiveDate} · verified {m.lastVerifiedDate || m.effectiveDate}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </ShellFrame>
  );
}

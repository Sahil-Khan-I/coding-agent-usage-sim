"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { ArrowRight, ChevronDown, ChevronUp, Sparkles, ShieldCheck } from "lucide-react";
import { formatDurationMs, formatPct, formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet, apiPost, buildFilterQueryString } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";
import { EChart } from "@/components/EChart";
import { ActivityCalendar, type CalendarDay } from "@/components/ActivityCalendar";
import { CostMicroscope, type CostMicroscopeData } from "@/components/CostMicroscope";
import { WeeklyActivityHeatmap, type DayHourHeatmapCell } from "@/components/WeeklyActivityHeatmap";

interface OverviewResponse {
  totals: {
    totalEvents: number;
    sessions: number;
    projects: number;
    models: number;
    modelRequests: number;
    toolCalls: number;
    errors: number;
    retries: number;
    activeTimeMs: number;
    activeDays: number;
    longestStreak: number;
    sessionsWithoutTokenBreakdown: number;
    inputTokens: number | null;
    outputTokens: number | null;
    cacheReadTokens: number | null;
    cacheWriteTokens: number | null;
    reasoningTokens: number | null;
    totalTokens: number | null;
    summaryOnlyTokens: number;
    summaryOnlySessions: number;
    cacheHitShare: number | null;
    actualUsd: number | null;
    estimatedUsd: number | null;
  };
  daily: Array<{
    day: string;
    requests: number;
    toolCalls: number;
    inputTokens: number;
    outputTokens: number;
    cacheReadTokens: number;
    cacheWriteTokens: number;
    summaryOnlyTokens: number;
    estimatedUsd: number;
  }>;
  agents: Array<{
    agentId: string;
    sessions: number;
    activeDays: number;
    modelRequests: number;
    toolCalls: number;
    inputTokens: number | null;
    outputTokens: number | null;
    cacheReadTokens: number | null;
    summaryOnlyTokens: number;
    summaryOnlySessions: number;
    estimatedUsd: number | null;
  }>;
  models: Array<{
    model: string;
    provider: string | null;
    tier: string;
    requests: number;
    pricedRequests?: number;
    inputTokens: number;
    outputTokens: number;
    cacheReadTokens: number;
    cacheWriteTokens: number;
    estimatedUsd: number;
  }>;
  topProjects: Array<{ projectId: string; name: string; requests: number; tokens: number; estimatedUsd: number }>;
  topSessions: Array<{
    sessionId: string;
    agentId: string;
    primaryModel: string | null;
    projectName: string | null;
    durationMs: number | null;
    modelRequests: number;
    estimatedUsd: number | null;
  }>;
  toolCategories: Array<{ category: string; count: number }>;
  pricingCoverage: { totalTokenizedRequests: number; pricedRequests: number; coverageShare: number | null };
  previousPeriod?: { dateFrom: string; dateTo: string; modelRequests: number; totalTokens: number | null; estimatedUsd: number | null } | null;
  hasSimulatedData: boolean;
}

interface BudgetStatus {
  monthStart: string;
  monthlyApiEquivLimitUsd: number | null;
  monthlyActualSpendLimitUsd: number | null;
  alertsEnabled: boolean;
  currentMonthApiEquivUsd: number;
  currentMonthActualSpendUsd: number;
  apiEquivUtilization: number | null;
  actualSpendUtilization: number | null;
}

interface InsightItem {
  id: string;
  category: string;
  severity: string;
  title: string;
  evidence: string;
  metric: string;
  baseline: string;
  confidence: string;
  link: string;
  recommendation: string;
  calculation?: string;
}

function groupPeriod(
  daily: OverviewResponse["daily"],
  resolution: "daily" | "weekly" | "monthly"
) {
  if (resolution === "daily") return daily;
  const buckets = new Map<string, OverviewResponse["daily"][number]>();
  for (const d of daily) {
    let key = d.day;
    if (resolution === "monthly") {
      key = d.day.slice(0, 7);
    } else if (resolution === "weekly") {
      const dt = new Date(`${d.day}T00:00:00Z`);
      const day = dt.getUTCDay() || 7;
      dt.setUTCDate(dt.getUTCDate() - day + 1);
      key = dt.toISOString().slice(0, 10);
    }
    const prev = buckets.get(key) || {
      day: key,
      requests: 0,
      toolCalls: 0,
      inputTokens: 0,
      outputTokens: 0,
      cacheReadTokens: 0,
      cacheWriteTokens: 0,
      summaryOnlyTokens: 0,
      estimatedUsd: 0,
    };
    prev.requests += d.requests;
    prev.toolCalls += d.toolCalls;
    prev.inputTokens += d.inputTokens;
    prev.outputTokens += d.outputTokens;
    prev.cacheReadTokens += d.cacheReadTokens;
    prev.cacheWriteTokens += d.cacheWriteTokens;
    prev.summaryOnlyTokens += d.summaryOnlyTokens;
    prev.estimatedUsd += d.estimatedUsd;
    buckets.set(key, prev);
  }
  return Array.from(buckets.values());
}

export function OverviewView() {
  const { filters, setFilters, linkWithFilters } = useGlobalFilters();
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [calDays, setCalDays] = useState<CalendarDay[]>([]);
  const [dayHourHeatmap, setDayHourHeatmap] = useState<DayHourHeatmapCell[]>([]);
  const [microscope, setMicroscope] = useState<CostMicroscopeData | null>(null);
  const [subMonthlyUsd, setSubMonthlyUsd] = useState<number>(0);
  const [budget, setBudget] = useState<BudgetStatus | null>(null);
  const [insights, setInsights] = useState<InsightItem[]>([]);
  const [expandedInsight, setExpandedInsight] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [resolution, setResolution] = useState<"daily" | "weekly" | "monthly">("daily");
  const [chartMode, setChartMode] = useState<"expenditure" | "cumulative" | "tokens">("expenditure");
  const [breakdownTab, setBreakdownTab] = useState<"models" | "agents" | "projects">("models");
  const [error, setError] = useState<string | null>(null);

  const fetchAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    const qs = buildFilterQueryString(filters);
    try {
      const ov = await apiGet<OverviewResponse>(`/api/overview${qs}`);
      setData(ov);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load observatory data");
    } finally {
      setLoading(false);
    }
    apiGet<{ expenditure: { subscriptionMonthlyUsd: number } }>(
      `/api/costs${filters.includeSimulated ? "?includeSimulated=true" : ""}`
    )
      .then((c) => setSubMonthlyUsd(c.expenditure.subscriptionMonthlyUsd || 0))
      .catch(() => {});
    apiGet<{ insights: InsightItem[] }>(`/api/insights${filters.includeSimulated ? "?includeSimulated=true" : ""}`)
      .then((ins) => setInsights(ins.insights))
      .catch(() => {});
    apiGet<BudgetStatus>("/api/settings/budgets")
      .then(setBudget)
      .catch(() => {});
    apiGet<{ days: CalendarDay[]; dayHourHeatmap: DayHourHeatmapCell[] }>(`/api/activity/calendar${qs}`)
      .then((c) => {
        setCalDays(c.days);
        setDayHourHeatmap(c.dayHourHeatmap || []);
      })
      .catch(() => {});
  }, [filters]);

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  const expenditureOption = useMemo<EChartsOption>(() => {
    const grouped = groupPeriod(data?.daily || [], resolution);
    const labels = grouped.map((d) => d.day);

    if (chartMode === "tokens") {
      return {
        tooltip: { trigger: "axis" },
        legend: { top: 0, right: 8, textStyle: { color: "var(--chart-label)", fontSize: 11 } },
        dataZoom: [{ type: "inside" }],
        grid: { left: 56, right: 16, top: 32, bottom: 28 },
        xAxis: { type: "category", data: labels, axisLabel: { color: "var(--chart-label)", fontSize: 11 } },
        yAxis: {
          type: "value",
          splitLine: { lineStyle: { color: "var(--chart-grid)", type: "dashed" } },
          axisLabel: {
            color: "var(--chart-label)",
            fontSize: 11,
            formatter: (v: number) => (v >= 1_000_000 ? `${(v / 1_000_000).toFixed(1)}M` : v >= 1000 ? `${Math.round(v / 1000)}K` : `${v}`),
          },
        },
        series: [
          { name: "Uncached input", type: "bar", stack: "t", data: grouped.map((d) => d.inputTokens), itemStyle: { color: "#1f5c3a" } },
          { name: "Cache read", type: "bar", stack: "t", data: grouped.map((d) => d.cacheReadTokens), itemStyle: { color: "#79a8d8" } },
          { name: "Output", type: "bar", stack: "t", data: grouped.map((d) => d.outputTokens), itemStyle: { color: "#dc8566", borderRadius: [3, 3, 0, 0] } },
          { name: "Session summary-only", type: "bar", stack: "t", data: grouped.map((d) => d.summaryOnlyTokens), itemStyle: { color: "#9b84bf", borderRadius: [3, 3, 0, 0] } },
        ],
      };
    }

    if (chartMode === "cumulative") {
      let running = 0;
      const cumData = grouped.map((d) => {
        running += d.estimatedUsd;
        return Number(running.toFixed(2));
      });
      const series: EChartsOption["series"] = [
        {
          name: "Cumulative API-equivalent",
          type: "line",
          smooth: true,
          data: cumData,
          itemStyle: { color: "#1f5c3a" },
          areaStyle: { color: "rgba(31,92,58,0.12)" },
        },
      ];
      if (subMonthlyUsd > 0) {
        series.push({
          name: "Monthly subscription fee",
          type: "line",
          symbol: "none",
          lineStyle: { type: "dashed", color: "#7a5ac8" },
          data: grouped.map(() => subMonthlyUsd),
        });
      }
      return {
        tooltip: { trigger: "axis" },
        legend: { top: 0, right: 8, textStyle: { color: "var(--chart-label)", fontSize: 11 } },
        dataZoom: [{ type: "inside" }],
        grid: { left: 54, right: 16, top: 32, bottom: 28 },
        xAxis: { type: "category", data: labels, axisLabel: { color: "var(--chart-label)", fontSize: 11 } },
        yAxis: { type: "value", splitLine: { lineStyle: { color: "var(--chart-grid)", type: "dashed" } }, axisLabel: { color: "var(--chart-label)", fontSize: 11, formatter: "${value}" } },
        series,
      };
    }

    // Period expenditure bars
    const half = Math.floor(grouped.length / 2);
    const prevSlice = half > 2 ? grouped.slice(0, half).map((d) => Number(d.estimatedUsd.toFixed(2))) : [];
    const curSlice = half > 2 ? grouped.slice(half) : grouped;
    return {
      tooltip: { trigger: "axis" },
      legend: { top: 0, right: 8, textStyle: { color: "var(--chart-label)", fontSize: 11 } },
      dataZoom: [{ type: "inside" }],
      grid: { left: 52, right: 16, top: 32, bottom: 28 },
      xAxis: { type: "category", data: curSlice.map((d) => d.day), axisLabel: { color: "var(--chart-label)", fontSize: 11 } },
      yAxis: { type: "value", splitLine: { lineStyle: { color: "var(--chart-grid)", type: "dashed" } }, axisLabel: { color: "var(--chart-label)", fontSize: 11, formatter: "${value}" } },
      series: [
        {
          name: "API-equivalent USD",
          type: "bar",
          data: curSlice.map((d) => Number(d.estimatedUsd.toFixed(2))),
          itemStyle: { color: "#1f5c3a", borderRadius: [4, 4, 0, 0] },
        },
        ...(prevSlice.length > 0
          ? [
              {
                name: "Prior half comparison",
                type: "line" as const,
                smooth: true,
                symbol: "none",
                lineStyle: { type: "dotted" as const, color: "var(--chart-comparison)" },
                data: curSlice.map((_, i) => prevSlice[i] ?? null),
              },
            ]
          : []),
      ],
    };
  }, [chartMode, data, resolution, subMonthlyUsd]);

  const handleLoadDemo = async () => {
    await apiPost("/api/demo/seed");
    setFilters({ includeSimulated: true, preset: "30d" });
    fetchAll();
  };

  const t = data?.totals;
  const cov = data?.pricingCoverage;
  const prev = data?.previousPeriod;
  const topAgent = data?.agents?.[0];
  const topModel = data?.models?.[0];
  const topProject = data?.topProjects?.[0];
  const apiDeltaPct =
    t?.estimatedUsd != null && prev?.estimatedUsd != null && prev.estimatedUsd > 0
      ? ((t.estimatedUsd - prev.estimatedUsd) / prev.estimatedUsd) * 100
      : null;

  const breakdownRows = useMemo(() => {
    if (!data) return [];
    if (breakdownTab === "models") {
      return data.models.slice(0, 6).map((m) => {
        const tokens = m.inputTokens + m.outputTokens + m.cacheReadTokens + m.cacheWriteTokens;
        const pricedRequests = m.pricedRequests ?? 0;
        const tokenSummary = tokens > 0 ? `${formatTokens(tokens)} tokens` : "token telemetry unavailable";
        return {
          key: m.model,
          label: m.model,
          sub: `${m.provider || "unknown"} · ${m.requests.toLocaleString()} reqs · ${tokenSummary} · ${pricedRequests.toLocaleString()}/${m.requests.toLocaleString()} priced`,
          usd: pricedRequests === 0 ? null : m.estimatedUsd,
          volume: m.requests,
          href: linkWithFilters(`/explorer?model=${encodeURIComponent(m.model)}`),
        };
      });
    }
    if (breakdownTab === "agents") {
      return data.agents.map((a) => ({
        key: a.agentId,
        label: a.agentId,
        sub: `${a.sessions.toLocaleString()} sessions · ${a.modelRequests.toLocaleString()} reqs`,
        usd: a.estimatedUsd,
        volume: a.modelRequests,
        href: linkWithFilters(`/explorer?agentId=${encodeURIComponent(a.agentId)}`),
      }));
    }
    return data.topProjects.slice(0, 6).map((p) => ({
      key: p.projectId,
      label: p.name,
      sub: `${p.requests.toLocaleString()} reqs · ${formatTokens(p.tokens)} tokens`,
      usd: p.estimatedUsd,
      volume: p.requests,
      href: linkWithFilters(`/projects?project=${encodeURIComponent(p.projectId)}`),
    }));
  }, [breakdownTab, data, linkWithFilters]);

  const maxBreakdownUsd = Math.max(0, ...breakdownRows.map((r) => r.usd || 0));
  const maxBreakdownVol = Math.max(1, ...breakdownRows.map((r) => r.volume));

  return (
    <ShellFrame onScanCompleted={fetchAll}>
      {error && (
        <div className="mb-5 p-4 rounded-xl border border-[var(--danger)] bg-[var(--danger-bg)] text-sm flex items-center justify-between">
          <span>Unable to reach local AgentScope service: {error}</span>
          <button type="button" onClick={fetchAll} className="btn-tactile">
            Retry
          </button>
        </div>
      )}

      {/* Stage 1 & 2: Editorial Story Lead */}
      <section className="mb-6">
        <div className="flex flex-wrap items-center gap-2 mb-2">
          <span className="pastel-pill pill-sage">
            <ShieldCheck className="w-3.5 h-3.5" />
            Observed locally · Zero cloud uploads
          </span>
          {cov && cov.totalTokenizedRequests > 0 && (
            <Link href="/data-quality" className="pastel-pill pill-sky hover:opacity-90">
              Pricing coverage: {cov.pricedRequests.toLocaleString()}/{cov.totalTokenizedRequests.toLocaleString()} (
              {formatPct(cov.coverageShare)})
            </Link>
          )}
          {filters.includeSimulated && (
            <span className="pastel-pill pill-butter">Includes simulated demo dataset</span>
          )}
        </div>

        <h1 className="font-editorial text-3xl sm:text-4xl font-semibold tracking-tight text-[var(--ink)] max-w-4xl leading-[1.15]">
          {loading ? (
            "Loading your AI coding observatory..."
          ) : !t || t.totalEvents === 0 ? (
            "No observed agent telemetry in this filter window yet."
          ) : (
            <>
              {formatTokens(t.totalTokens)} tokens across{" "}
              {t.sessions.toLocaleString()} sessions —{" "}
              {t.estimatedUsd !== null && (t.estimatedUsd > 0 || (cov?.pricedRequests || 0) > 0)
                ? `valued at ${formatUsd(t.estimatedUsd)} API-equivalent${
                    subMonthlyUsd > 0 ? ` vs ${formatUsd(subMonthlyUsd)}/mo in subscriptions` : ""
                  }`
                : "API-equivalent unpriced for unrecognized models"}
              .
            </>
          )}
        </h1>

        <p className="mt-1.5 text-sm text-[var(--ink-muted)] max-w-3xl">
          {topAgent ? `Top agent: ${topAgent.agentId}` : ""}
          {topModel ? ` · Top model: ${topModel.model}` : ""}
          {topProject ? ` · Top project: ${topProject.name}` : ""}. Estimated API-equivalent values remain strictly
          separate from actual billed invoices ({formatUsd(t?.actualUsd)}) and subscriptions.
        </p>
        {apiDeltaPct !== null && prev && (
          <div className="mt-2 inline-flex items-center gap-2 text-xs px-2.5 py-1 rounded-md border border-[var(--border)] bg-[var(--surface)]">
            <span className="text-[var(--ink-muted)]">vs previous window ({prev.dateFrom} → {prev.dateTo}):</span>
            <span className={`font-mono-tech font-semibold ${apiDeltaPct > 0 ? "text-[var(--peach-ink)]" : "text-[var(--sage-ink)]"}`}>
              {apiDeltaPct >= 0 ? "+" : ""}{apiDeltaPct.toFixed(1)}% ({formatUsd(prev.estimatedUsd)})
            </span>
          </div>
        )}
        {budget && budget.alertsEnabled && (budget.monthlyApiEquivLimitUsd || budget.monthlyActualSpendLimitUsd) && (
          <div className="mt-2 flex flex-wrap gap-3 text-xs">
            {budget.monthlyApiEquivLimitUsd && (
              <Link href="/settings" className="px-2.5 py-1 rounded-md border border-[var(--border)] bg-[var(--surface)] hover:border-[var(--border-strong)]">
                Monthly API-equiv budget: <strong className="font-mono-tech">{formatUsd(budget.currentMonthApiEquivUsd)}</strong> / {formatUsd(budget.monthlyApiEquivLimitUsd)} ({((budget.apiEquivUtilization || 0) * 100).toFixed(0)}%)
              </Link>
            )}
            {budget.monthlyActualSpendLimitUsd && (
              <Link href="/settings" className="px-2.5 py-1 rounded-md border border-[var(--border)] bg-[var(--surface)] hover:border-[var(--border-strong)]">
                Monthly actual spend budget: <strong className="font-mono-tech">{formatUsd(budget.currentMonthActualSpendUsd)}</strong> / {formatUsd(budget.monthlyActualSpendLimitUsd)} ({((budget.actualSpendUtilization || 0) * 100).toFixed(0)}%)
              </Link>
            )}
          </div>
        )}
        {t && t.sessionsWithoutTokenBreakdown > 0 && (
          <p className="mt-2 text-xs text-[var(--ink-muted)] max-w-3xl">
            {t.sessionsWithoutTokenBreakdown.toLocaleString()} of {t.sessions.toLocaleString()} sessions have no input/output token breakdown.
            Source summary totals are shown separately when available; metadata-only sources such as Antigravity cannot contribute token counts.
          </p>
        )}

        {!loading && (!t || t.totalEvents === 0) && (
          <div className="mt-5 flex flex-wrap items-center gap-3 p-5 panel-surface">
            <div className="flex-1 min-w-[240px]">
              <div className="text-sm font-semibold">Start with real local logs or explore the simulated demo</div>
              <p className="text-xs text-[var(--ink-muted)] mt-1">
                Run first-run discovery or seed an explicitly tagged simulated demo.
              </p>
            </div>
            <Link href="/onboarding" className="btn-tactile btn-tactile-primary">
              Run Discovery Wizard
            </Link>
            <button type="button" onClick={handleLoadDemo} className="btn-tactile">
              <Sparkles className="w-3.5 h-3.5" />
              Load Simulated Demo
            </button>
          </div>
        )}
      </section>

      {t && t.totalEvents > 0 && (
        <>
          {/* Two Prominent Primary Metrics */}
          <section className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
            <button
              type="button"
              onClick={() =>
                setMicroscope({
                  title: "Total Observed Token Consumption",
                  subtitle: `${t.sessions.toLocaleString()} sessions · ${t.modelRequests.toLocaleString()} model requests`,
                  inputTokens: t.inputTokens,
                  cacheReadTokens: t.cacheReadTokens,
                  cacheWriteTokens: t.cacheWriteTokens,
                  outputTokens: t.outputTokens,
                  reasoningTokens: t.reasoningTokens,
                  summaryOnlyTokens: t.summaryOnlyTokens,
                  estimatedUsd: t.estimatedUsd !== null && (cov?.pricedRequests || 0) > 0 ? t.estimatedUsd : null,
                  pricingConfidence: (cov?.pricedRequests || 0) > 0 ? "registry" : "unavailable",
                  recordsCount: t.modelRequests,
                })
              }
              className="panel-surface p-5 text-left hover:border-[var(--border-strong)] transition-colors cursor-pointer"
            >
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--ink-faint)]">
                1. Total Observed Consumption
              </div>
              <div className="font-editorial text-4xl sm:text-5xl font-semibold num-tabular mt-1">
                {formatTokens(t.totalTokens)}
              </div>
              <div className="text-xs text-[var(--ink-muted)] mt-1.5 font-mono-tech">
                {formatTokens(t.inputTokens)} uncached · {formatTokens(t.cacheReadTokens)} cache read ({formatPct(t.cacheHitShare)}) · {formatTokens(t.outputTokens)} out
              </div>
              {t.summaryOnlyTokens > 0 && (
                <div className="text-xs text-[var(--ink-muted)] mt-1">
                  Includes {formatTokens(t.summaryOnlyTokens)} from {t.summaryOnlySessions.toLocaleString()} session summaries; input/output split unavailable.
                </div>
              )}
            </button>

            <button
              type="button"
              onClick={() =>
                setMicroscope({
                  title: "Estimated API-Equivalent Expenditure",
                  subtitle: `Registry pricing coverage: ${cov?.pricedRequests || 0}/${cov?.totalTokenizedRequests || 0}`,
                  inputTokens: t.inputTokens,
                  cacheReadTokens: t.cacheReadTokens,
                  cacheWriteTokens: t.cacheWriteTokens,
                  outputTokens: t.outputTokens,
                  reasoningTokens: t.reasoningTokens,
                  estimatedUsd: t.estimatedUsd !== null && (cov?.pricedRequests || 0) > 0 ? t.estimatedUsd : null,
                  pricingConfidence: (cov?.pricedRequests || 0) > 0 ? "registry" : "unavailable",
                  recordsCount: cov?.totalTokenizedRequests || t.modelRequests,
                })
              }
              className="panel-surface p-5 text-left hover:border-[var(--border-strong)] transition-colors cursor-pointer"
            >
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--ink-faint)]">
                2. API-Equivalent Value (click to audit)
              </div>
              <div className="font-editorial text-4xl sm:text-5xl font-semibold num-tabular mt-1">
                {(cov?.pricedRequests || 0) === 0 ? "Unpriced" : formatUsd(t.estimatedUsd)}
              </div>
              <div className="text-xs text-[var(--ink-muted)] mt-1.5">
                Actual billed API: {formatUsd(t.actualUsd)} · Subscriptions: {subMonthlyUsd > 0 ? `${formatUsd(subMonthlyUsd)}/mo` : "$0.00/mo"}
              </div>
            </button>
          </section>

          {/* Compact Tabular Secondary Strip */}
          <section className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 border border-[var(--border)] bg-[var(--surface)] rounded-xl overflow-hidden mb-6">
            {[
              {
                label: "Uncached Input",
                value: formatTokens(t.inputTokens),
                sub: "Fresh prompt tokens",
                href: linkWithFilters("/context"),
              },
              {
                label: "Cache Read",
                value: formatTokens(t.cacheReadTokens),
                sub: `${formatPct(t.cacheHitShare)} hit ratio`,
                href: linkWithFilters("/context"),
              },
              {
                label: "Output Tokens",
                value: formatTokens(t.outputTokens),
                sub: t.reasoningTokens !== null ? `${formatTokens(t.reasoningTokens)} reasoning` : "Generated tokens",
                href: linkWithFilters("/models"),
              },
              {
                label: "Error / Retry",
                value: `${t.errors.toLocaleString()} / ${t.retries.toLocaleString()}`,
                sub: "Observed events",
                href: linkWithFilters("/sessions"),
              },
              {
                label: "Sessions & Requests",
                value: `${t.sessions.toLocaleString()}`,
                sub: `${t.modelRequests.toLocaleString()} reqs · ${t.toolCalls.toLocaleString()} tools`,
                href: linkWithFilters("/sessions"),
              },
              {
                label: "Active Span & Streak",
                value: formatDurationMs(t.activeTimeMs),
                sub: `${t.activeDays} active days · ${t.longestStreak}d streak`,
                href: linkWithFilters("/agents"),
              },
            ].map((m, idx) => (
              <Link
                key={m.label}
                href={m.href}
                className={`p-4 hover:bg-[var(--surface-inset)]/60 transition-colors ${
                  idx > 0 ? "border-t sm:border-t-0 sm:border-l border-[var(--border)]" : ""
                }`}
              >
                <div className="text-[11px] font-medium text-[var(--ink-muted)] uppercase tracking-wider">{m.label}</div>
                <div className="mt-1 text-xl font-semibold num-tabular text-[var(--ink)]">{m.value}</div>
                <div className="mt-0.5 text-[11px] text-[var(--ink-faint)] num-tabular truncate">{m.sub}</div>
              </Link>
            ))}
          </section>

          {/* Stage 2 & 3: Large Interactive Expenditure Chart + Proportional Breakdown */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
            <section className="lg:col-span-8 panel-surface p-5">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                <div>
                  <h2 className="text-base font-semibold">Expenditure &amp; Volume Trajectory</h2>
                  <p className="text-xs text-[var(--ink-muted)]">Scroll or pinch chart to zoom · compare against prior half or subscription fee</p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <div className="inline-flex p-0.5 rounded-lg border border-[var(--border)] bg-[var(--surface-inset)] text-xs">
                    {(["daily", "weekly", "monthly"] as const).map((r) => (
                      <button
                        key={r}
                        type="button"
                        onClick={() => setResolution(r)}
                        className={`px-2 py-1 rounded-md capitalize cursor-pointer ${
                          resolution === r ? "bg-[var(--surface)] font-medium text-[var(--ink)]" : "text-[var(--ink-muted)]"
                        }`}
                      >
                        {r}
                      </button>
                    ))}
                  </div>
                  <div className="inline-flex p-0.5 rounded-lg border border-[var(--border)] bg-[var(--surface-inset)] text-xs">
                    {(
                      [
                        ["expenditure", "Period $"],
                        ["cumulative", "Cumulative $"],
                        ["tokens", "Tokens"],
                      ] as const
                    ).map(([k, lbl]) => (
                      <button
                        key={k}
                        type="button"
                        onClick={() => setChartMode(k)}
                        className={`px-2 py-1 rounded-md cursor-pointer ${
                          chartMode === k ? "bg-[var(--surface)] font-medium text-[var(--ink)]" : "text-[var(--ink-muted)]"
                        }`}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
              <EChart option={expenditureOption} height={280} />
            </section>

            {/* Compact Proportional Expenditure Bars */}
            <section className="lg:col-span-4 panel-surface p-5 flex flex-col">
              <div className="flex items-center justify-between gap-2 mb-3">
                <h2 className="text-base font-semibold">Where Cost Originated</h2>
                <div className="inline-flex p-0.5 rounded-lg border border-[var(--border)] bg-[var(--surface-inset)] text-[11px]">
                  {(["models", "agents", "projects"] as const).map((tab) => (
                    <button
                      key={tab}
                      type="button"
                      onClick={() => setBreakdownTab(tab)}
                      className={`px-2 py-0.5 rounded capitalize cursor-pointer ${
                        breakdownTab === tab ? "bg-[var(--surface)] font-medium text-[var(--ink)]" : "text-[var(--ink-muted)]"
                      }`}
                    >
                      {tab}
                    </button>
                  ))}
                </div>
              </div>

              <div className="space-y-3 flex-1">
                {breakdownRows.length === 0 ? (
                  <div className="text-xs text-[var(--ink-muted)] py-6">No breakdown records in window.</div>
                ) : (
                  breakdownRows.map((row) => (
                    <Link key={row.key} href={row.href} className="block group">
                      <div className="flex items-center justify-between text-xs mb-1">
                        <span className="font-mono-tech font-medium truncate group-hover:text-[var(--accent)]">
                          {row.label}
                        </span>
                        <span className="num-tabular font-semibold shrink-0 ml-2">
                          {row.usd === null ? "Estimate unavailable" : formatUsd(row.usd)}
                        </span>
                      </div>
                      <div className="h-2 rounded-full bg-[var(--surface-inset)] overflow-hidden">
                        <div
                          className="h-full rounded-full bg-[var(--accent)] transition-all"
                          style={{
                            width: `${Math.max(
                              4,
                              maxBreakdownUsd > 0 ? ((row.usd || 0) / maxBreakdownUsd) * 100 : (row.volume / maxBreakdownVol) * 100,
                            )}%`,
                          }}
                        />
                      </div>
                      <div className="text-[11px] text-[var(--ink-faint)] mt-0.5">{row.sub}</div>
                    </Link>
                  ))
                )}
              </div>
            </section>
          </div>

          {/* Stage 4: Top 5 Expensive Sessions & Projects + Hour-of-Day Activity + Expandable Insights */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
            <section className="lg:col-span-6 panel-surface p-5">
              <div className="flex items-center justify-between mb-3">
                <h2 className="text-base font-semibold">Top 5 Most Expensive Sessions</h2>
                <Link href={linkWithFilters("/sessions")} className="text-xs text-[var(--accent)] hover:underline">
                  All sessions →
                </Link>
              </div>
              <div className="divide-y divide-[var(--border)]">
                {data.topSessions.map((s) => (
                  <Link
                    key={s.sessionId}
                    href={linkWithFilters(`/sessions/${encodeURIComponent(s.sessionId)}`)}
                    className="py-2.5 flex items-center justify-between gap-3 hover:bg-[var(--surface-inset)]/50 px-1 rounded transition-colors"
                  >
                    <div className="min-w-0">
                      <div className="font-mono-tech text-xs font-semibold truncate">{s.sessionId}</div>
                      <div className="text-[11px] text-[var(--ink-muted)]">
                        {s.agentId} · {s.projectName || "unassigned"} · {s.modelRequests} reqs · {formatDurationMs(s.durationMs)}
                      </div>
                    </div>
                    <span className="num-tabular text-sm font-semibold shrink-0">{formatUsd(s.estimatedUsd)}</span>
                  </Link>
                ))}
              </div>
            </section>

            <div className="lg:col-span-6">
              <WeeklyActivityHeatmap data={dayHourHeatmap} />
            </div>
          </div>

          <div className="mb-6">
            <ActivityCalendar days={calDays} includeSimulated={Boolean(filters.includeSimulated)} />
          </div>

          <CostMicroscope data={microscope} onClose={() => setMicroscope(null)} />

          {/* Expandable Evidence-Based Efficiency Insights */}
          <section className="panel-surface p-5">
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-base font-semibold">Evidence-Based Usage &amp; Efficiency Analysis</h2>
              <span className="text-xs text-[var(--ink-muted)]">Deterministic · Click any insight for calculation</span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {insights.slice(0, 6).map((ins) => {
                const isOpen = expandedInsight === ins.id;
                return (
                  <div key={ins.id} className="p-3.5 rounded-lg border border-[var(--border)] bg-[var(--surface-raised)]">
                    <div className="flex items-center justify-between gap-2 mb-1">
                      <span
                        className={`pastel-pill ${
                          ins.severity === "medium" ? "pill-butter" : ins.severity === "high" ? "pill-peach" : "pill-sky"
                        }`}
                      >
                        {ins.category}
                      </span>
                      <span className="font-mono-tech text-xs font-semibold">{ins.metric}</span>
                    </div>
                    <div className="text-sm font-semibold">{ins.title}</div>
                    <p className="text-xs text-[var(--ink-muted)] mt-1">{ins.evidence}</p>
                    <div className="mt-2 flex items-center justify-between text-[11px]">
                      <button
                        type="button"
                        onClick={() => setExpandedInsight(isOpen ? null : ins.id)}
                        className="inline-flex items-center gap-1 text-[var(--ink-muted)] hover:text-[var(--ink)] cursor-pointer"
                      >
                        {isOpen ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                        {isOpen ? "Hide calculation" : "Show calculation"}
                      </button>
                      <Link href={linkWithFilters(ins.link)} className="text-[var(--accent)] hover:underline inline-flex items-center gap-1">
                        Inspect <ArrowRight className="w-3 h-3" />
                      </Link>
                    </div>
                    {isOpen && ins.calculation && (
                      <div className="mt-2 p-2 rounded bg-[var(--surface-inset)] font-mono-tech text-[11px] text-[var(--ink-muted)]">
                        {ins.calculation}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </section>
        </>
      )}
    </ShellFrame>
  );
}

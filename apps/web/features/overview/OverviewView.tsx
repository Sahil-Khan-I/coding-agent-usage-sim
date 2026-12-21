"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { ArrowRight, Sparkles, AlertTriangle, ShieldCheck, Layers } from "lucide-react";
import { formatDurationMs, formatPct, formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet, apiPost, buildFilterQueryString } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";
import { EChart } from "@/components/EChart";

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
    errorRate: number | null;
    retryRate: number | null;
    activeTimeMs: number;
    activeDays: number;
    longestStreak: number;
    inputTokens: number | null;
    outputTokens: number | null;
    cacheReadTokens: number | null;
    cacheWriteTokens: number | null;
    reasoningTokens: number | null;
    cacheHitShare: number | null;
    actualUsd: number | null;
    estimatedUsd: number | null;
  };
  daily: Array<{
    day: string;
    sessions: number;
    requests: number;
    toolCalls: number;
    inputTokens: number;
    outputTokens: number;
    cacheReadTokens: number;
    cacheWriteTokens: number;
    estimatedUsd: number;
    actualUsd: number;
  }>;
  agents: Array<{
    agentId: string;
    sessions: number;
    activeDays: number;
    modelRequests: number;
    toolCalls: number;
    errors: number;
    inputTokens: number | null;
    outputTokens: number | null;
    cacheReadTokens: number | null;
    estimatedUsd: number | null;
  }>;
  models: Array<{
    model: string;
    provider: string | null;
    tier: string;
    requests: number;
    inputTokens: number;
    outputTokens: number;
    cacheReadTokens: number;
    cacheWriteTokens: number;
    estimatedUsd: number;
  }>;
  toolCategories: Array<{ category: string; count: number }>;
  hasSimulatedData: boolean;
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
}

export function OverviewView() {
  const { filters, setFilters, linkWithFilters } = useGlobalFilters();
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [insights, setInsights] = useState<InsightItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [chartMetric, setChartMetric] = useState<"tokens" | "cost" | "requests">("tokens");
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
    apiGet<{ insights: InsightItem[] }>(`/api/insights${filters.includeSimulated ? "?includeSimulated=true" : ""}`)
      .then((ins) => setInsights(ins.insights))
      .catch(() => {});
  }, [filters]);

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  const trendOption = useMemo<EChartsOption>(() => {
    const daily = data?.daily || [];
    const days = daily.map((d) => d.day);
    if (chartMetric === "cost") {
      return {
        tooltip: { trigger: "axis" },
        grid: { left: 48, right: 16, top: 20, bottom: 28 },
        xAxis: { type: "category", data: days, axisLine: { lineStyle: { color: "#c9cec3" } }, axisLabel: { color: "#666c65", fontSize: 11 } },
        yAxis: { type: "value", splitLine: { lineStyle: { color: "#e0e3dc", type: "dashed" } }, axisLabel: { color: "#666c65", fontSize: 11, formatter: "${value}" } },
        series: [
          {
            name: "API-equivalent USD",
            type: "bar",
            data: daily.map((d) => Number(d.estimatedUsd.toFixed(2))),
            itemStyle: { color: "#2c5e3f", borderRadius: [4, 4, 0, 0] },
          },
        ],
      };
    }
    if (chartMetric === "requests") {
      return {
        tooltip: { trigger: "axis" },
        grid: { left: 48, right: 16, top: 20, bottom: 28 },
        xAxis: { type: "category", data: days, axisLine: { lineStyle: { color: "#c9cec3" } }, axisLabel: { color: "#666c65", fontSize: 11 } },
        yAxis: { type: "value", splitLine: { lineStyle: { color: "#e0e3dc", type: "dashed" } }, axisLabel: { color: "#666c65", fontSize: 11 } },
        series: [
          {
            name: "Model requests",
            type: "bar",
            stack: "act",
            data: daily.map((d) => d.requests),
            itemStyle: { color: "#5b8e7d" },
          },
          {
            name: "Tool calls",
            type: "bar",
            stack: "act",
            data: daily.map((d) => d.toolCalls),
            itemStyle: { color: "#c98b5b", borderRadius: [4, 4, 0, 0] },
          },
        ],
      };
    }
    return {
      tooltip: { trigger: "axis" },
      legend: { top: 0, right: 8, textStyle: { color: "#666c65", fontSize: 11 } },
      grid: { left: 54, right: 16, top: 30, bottom: 28 },
      xAxis: { type: "category", data: days, axisLine: { lineStyle: { color: "#c9cec3" } }, axisLabel: { color: "#666c65", fontSize: 11 } },
      yAxis: {
        type: "value",
        splitLine: { lineStyle: { color: "#e0e3dc", type: "dashed" } },
        axisLabel: {
          color: "#666c65",
          fontSize: 11,
          formatter: (v: number) => (v >= 1_000_000 ? `${(v / 1_000_000).toFixed(1)}M` : v >= 1000 ? `${Math.round(v / 1000)}K` : `${v}`),
        },
      },
      series: [
        { name: "Uncached input", type: "bar", stack: "tok", data: daily.map((d) => d.inputTokens), itemStyle: { color: "#3d7a5a" } },
        { name: "Cache read", type: "bar", stack: "tok", data: daily.map((d) => d.cacheReadTokens), itemStyle: { color: "#7eb0c9" } },
        { name: "Output", type: "bar", stack: "tok", data: daily.map((d) => d.outputTokens), itemStyle: { color: "#d69458", borderRadius: [4, 4, 0, 0] } },
      ],
    };
  }, [chartMetric, data]);

  const handleLoadDemo = async () => {
    await apiPost("/api/demo/seed");
    setFilters({ includeSimulated: true, preset: "30d" });
    fetchAll();
  };

  const t = data?.totals;
  const topAgent = data?.agents?.[0];
  const topModel = data?.models?.[0];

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

      {/* Editorial Hero Header */}
      <section className="mb-8">
        <div className="flex flex-wrap items-center gap-2 mb-2">
          <span className="pastel-pill pill-sage">
            <ShieldCheck className="w-3.5 h-3.5" />
            Local-only telemetry
          </span>
          {filters.includeSimulated && (
            <span className="pastel-pill pill-butter">Includes simulated demo dataset</span>
          )}
        </div>

        <h1 className="text-2xl sm:text-3xl font-semibold tracking-tight text-[var(--ink)] max-w-3xl">
          {loading ? (
            "Loading your AI coding observatory..."
          ) : !t || t.totalEvents === 0 ? (
            "No observed agent telemetry in this filter window yet."
          ) : (
            <>
              Across {t.sessions.toLocaleString()} sessions on {t.activeDays} active days,{" "}
              {topAgent ? `${topAgent.agentId}` : "your agents"} led usage
              {topModel ? ` with ${topModel.model}` : ""}.
            </>
          )}
        </h1>

        <p className="mt-2 text-sm text-[var(--ink-muted)] max-w-2xl">
          API-equivalent valuations use versioned public list prices to measure workload scale — subscription plans
          bill separately and are tracked under Cost Intelligence.
        </p>

        {!loading && (!t || t.totalEvents === 0) && (
          <div className="mt-5 flex flex-wrap items-center gap-3 p-5 panel-surface">
            <div className="flex-1 min-w-[240px]">
              <div className="text-sm font-semibold">Start with real local logs or explore the simulated demo</div>
              <p className="text-xs text-[var(--ink-muted)] mt-1">
                AgentScope never populates fake numbers silently. Run first-run discovery or seed an explicitly tagged simulated demo.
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
          {/* Coherent Editorial Metric Strip */}
          <section className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 border-y border-[var(--border)] bg-[var(--surface)] rounded-xl overflow-hidden mb-8">
            {[
              {
                label: "Uncached Input",
                value: formatTokens(t.inputTokens),
                sub: `${formatTokens(t.outputTokens)} output`,
              },
              {
                label: "Cache Read / Write",
                value: formatTokens(t.cacheReadTokens),
                sub: t.cacheHitShare !== null ? `${formatPct(t.cacheHitShare)} hit share` : "Write: " + formatTokens(t.cacheWriteTokens),
              },
              {
                label: "Reasoning Tokens",
                value: formatTokens(t.reasoningTokens),
                sub: "Where reported by logs",
              },
              {
                label: "API-Equivalent",
                value: formatUsd(t.estimatedUsd),
                sub: t.actualUsd !== null ? `Actual billed: ${formatUsd(t.actualUsd)}` : "Actual bill: Unavailable",
              },
              {
                label: "Sessions & Calls",
                value: `${t.sessions.toLocaleString()}`,
                sub: `${t.modelRequests.toLocaleString()} reqs · ${t.toolCalls.toLocaleString()} tools`,
              },
              {
                label: "Active Time & Errors",
                value: formatDurationMs(t.activeTimeMs),
                sub: `${t.errors} errors · ${t.retries} retries`,
              },
            ].map((m, idx) => (
              <div
                key={m.label}
                className={`p-4 ${idx > 0 ? "border-t sm:border-t-0 sm:border-l border-[var(--border)]" : ""}`}
              >
                <div className="text-[11.5px] font-medium text-[var(--ink-muted)] uppercase tracking-wider">
                  {m.label}
                </div>
                <div className="mt-1.5 text-xl font-semibold num-tabular text-[var(--ink)]">{m.value}</div>
                <div className="mt-1 text-xs text-[var(--ink-faint)] num-tabular">{m.sub}</div>
              </div>
            ))}
          </section>

          {/* Primary Trend Visualization + Insights */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-8">
            <section className="lg:col-span-8 panel-surface p-5">
              <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                <div>
                  <h2 className="text-base font-semibold">Daily Usage Rhythm</h2>
                  <p className="text-xs text-[var(--ink-muted)]">
                    {t.activeDays} active days · longest streak {t.longestStreak} days · {t.projects} projects · {t.models} models
                  </p>
                </div>
                <div className="inline-flex p-0.5 rounded-lg border border-[var(--border)] bg-[var(--surface-inset)]">
                  {(["tokens", "cost", "requests"] as const).map((mode) => (
                    <button
                      key={mode}
                      type="button"
                      onClick={() => setChartMetric(mode)}
                      className={`px-2.5 py-1 rounded-md text-xs font-medium capitalize cursor-pointer ${
                        chartMetric === mode ? "bg-[var(--surface)] text-[var(--ink)] shadow-xs" : "text-[var(--ink-muted)]"
                      }`}
                    >
                      {mode}
                    </button>
                  ))}
                </div>
              </div>
              <EChart option={trendOption} height={280} />
            </section>

            {/* Deterministic Insights Column */}
            <section className="lg:col-span-4 flex flex-col gap-3">
              <div className="flex items-center justify-between">
                <h2 className="text-base font-semibold">Deterministic Insights</h2>
                <span className="text-[11px] text-[var(--ink-muted)]">Rule-based · Zero LLM</span>
              </div>
              {insights.length === 0 ? (
                <div className="panel-surface p-4 text-xs text-[var(--ink-muted)]">
                  Collect more multi-day sessions to surface comparative trends and cache baselines.
                </div>
              ) : (
                insights.slice(0, 4).map((ins) => (
                  <Link
                    key={ins.id}
                    href={linkWithFilters(ins.link)}
                    className="panel-surface p-4 hover:border-[var(--border-strong)] transition-colors block"
                  >
                    <div className="flex items-center justify-between gap-2 mb-1">
                      <span
                        className={`pastel-pill ${
                          ins.severity === "high"
                            ? "pill-peach"
                            : ins.severity === "medium"
                              ? "pill-butter"
                              : "pill-sky"
                        }`}
                      >
                        {ins.category}
                      </span>
                      <span className="font-mono-tech text-xs font-semibold text-[var(--ink)]">{ins.metric}</span>
                    </div>
                    <div className="text-sm font-semibold text-[var(--ink)]">{ins.title}</div>
                    <p className="text-xs text-[var(--ink-muted)] mt-1">{ins.evidence}</p>
                    <div className="mt-2 flex items-center justify-between text-[11px] text-[var(--ink-faint)]">
                      <span>Baseline: {ins.baseline}</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </div>
                  </Link>
                ))
              )}
            </section>
          </div>

          {/* Editorial Split: Agents & Models & Tool Categories */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <section className="lg:col-span-6 panel-surface p-5">
              <div className="flex items-center justify-between mb-3">
                <h2 className="text-base font-semibold">Agents Breakdown</h2>
                <Link href={linkWithFilters("/agents")} className="text-xs text-[var(--accent)] hover:underline">
                  Compare side-by-side →
                </Link>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs text-[var(--ink-faint)] border-b border-[var(--border)]">
                      <th className="pb-2 font-medium">Agent</th>
                      <th className="pb-2 font-medium text-right">Sessions</th>
                      <th className="pb-2 font-medium text-right">Tokens</th>
                      <th className="pb-2 font-medium text-right">API-Equiv</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.agents.map((a) => {
                      const tot =
                        a.inputTokens !== null || a.outputTokens !== null
                          ? (a.inputTokens || 0) + (a.outputTokens || 0) + (a.cacheReadTokens || 0)
                          : null;
                      return (
                        <tr key={a.agentId} className="border-b border-[var(--border)] last:border-0">
                          <td className="py-2.5 font-medium">{a.agentId}</td>
                          <td className="py-2.5 text-right num-tabular">{a.sessions.toLocaleString()}</td>
                          <td className="py-2.5 text-right num-tabular text-[var(--ink-muted)]">
                            {formatTokens(tot)}
                          </td>
                          <td className="py-2.5 text-right num-tabular font-medium">
                            {formatUsd(a.estimatedUsd)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="lg:col-span-6 panel-surface p-5">
              <div className="flex items-center justify-between mb-3">
                <h2 className="text-base font-semibold">Models & Tool Behaviour</h2>
                <Link href={linkWithFilters("/models")} className="text-xs text-[var(--accent)] hover:underline">
                  Model details →
                </Link>
              </div>
              <div className="space-y-2.5 mb-5">
                {data.models.slice(0, 5).map((m) => (
                  <div key={m.model} className="flex items-center justify-between text-sm">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-mono-tech text-xs truncate">{m.model}</span>
                      <span className="pastel-pill pill-lavender capitalize">{m.tier}</span>
                    </div>
                    <div className="flex items-center gap-4 shrink-0 text-xs num-tabular">
                      <span className="text-[var(--ink-muted)]">{m.requests.toLocaleString()} reqs</span>
                      <span className="font-semibold">{formatUsd(m.estimatedUsd)}</span>
                    </div>
                  </div>
                ))}
                {data.models.length === 0 && (
                  <div className="text-xs text-[var(--ink-muted)]">No model-level records in this filter window.</div>
                )}
              </div>

              {data.toolCategories.length > 0 && (
                <div className="pt-4 border-t border-[var(--border)]">
                  <div className="text-xs font-medium text-[var(--ink-muted)] mb-2 flex items-center gap-1.5">
                    <Layers className="w-3.5 h-3.5" />
                    Tool Execution Mix
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {data.toolCategories.map((tc) => (
                      <span key={tc.category} className="pastel-pill pill-sky num-tabular">
                        {tc.category}: {tc.count.toLocaleString()}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </ShellFrame>
  );
}

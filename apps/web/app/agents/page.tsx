"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { Info } from "lucide-react";
import { formatDurationMs, formatPct, formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet, buildFilterQueryString } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";
import { EChart } from "@/components/EChart";

interface AgentRow {
  agentId: string;
  name: string;
  sessions: number;
  activeDays: number;
  totalTokens: number | null;
  summaryOnlyTokens: number;
  summaryOnlySessions: number;
  inputTokens: number | null;
  outputTokens: number | null;
  cacheReadTokens: number | null;
  inputOutputRatio: number | null;
  cacheHitShare: number | null;
  avgSessionDurationMs: number | null;
  toolCallsPerSession: number;
  errors: number;
  retries: number;
  projectsCount: number;
  estimatedUsd: number | null;
  costPerSessionUsd: number | null;
}

interface MatrixRow {
  agentId: string;
  name: string;
  version: string;
  capabilities: Record<string, string | string[]>;
}

const CAP_KEYS = [
  ["installationDiscovery", "Discovery"],
  ["sessionHistory", "Sessions"],
  ["inputTokens", "Input"],
  ["outputTokens", "Output"],
  ["cachedTokens", "Cached"],
  ["reasoningTokens", "Reasoning"],
  ["toolCalls", "Tools"],
  ["modelIdentification", "Model"],
  ["projectIdentification", "Project"],
  ["actualCost", "Actual Cost"],
  ["quotaInformation", "Quota"],
  ["liveMonitoring", "Live"],
  ["historicalImport", "Import"],
] as const;

function capBadgeClass(status: string): string {
  if (status === "supported") return "pill-sage";
  if (status === "partial") return "pill-sky";
  if (status === "experimental") return "pill-butter";
  return "bg-[var(--surface-inset)] text-[var(--ink-faint)]";
}

export default function AgentsPage() {
  const { filters } = useGlobalFilters();
  const [note, setNote] = useState("");
  const [agents, setAgents] = useState<AgentRow[]>([]);
  const [matrix, setMatrix] = useState<MatrixRow[]>([]);

  const load = useCallback(async () => {
    const qs = buildFilterQueryString(filters);
    const [aRes, mRes] = await Promise.all([
      apiGet<{ methodologyNote: string; agents: AgentRow[] }>(`/api/agents${qs}`),
      apiGet<{ matrix: MatrixRow[] }>("/api/compatibility"),
    ]);
    setNote(aRes.methodologyNote);
    setAgents(aRes.agents);
    setMatrix(mRes.matrix);
  }, [filters]);

  useEffect(() => {
    load();
  }, [load]);

  const compareOption = useMemo<EChartsOption>(() => {
    return {
      tooltip: { trigger: "axis" },
      legend: { top: 0, textStyle: { color: "#666c65", fontSize: 11 } },
      grid: { left: 56, right: 24, top: 34, bottom: 30 },
      xAxis: { type: "category", data: agents.map((a) => a.name), axisLabel: { color: "#666c65", fontSize: 11 } },
      yAxis: { type: "value", splitLine: { lineStyle: { color: "#e0e3dc", type: "dashed" } } },
      series: [
        { name: "Sessions", type: "bar", data: agents.map((a) => a.sessions), itemStyle: { color: "#3d7a5a" } },
        { name: "Tools / session", type: "bar", data: agents.map((a) => a.toolCallsPerSession), itemStyle: { color: "#7eb0c9" } },
        { name: "Est. USD / session", type: "bar", data: agents.map((a) => a.costPerSessionUsd ?? 0), itemStyle: { color: "#d69458" } },
      ],
    };
  }, [agents]);

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Agent Comparison &amp; Compatibility</h1>
        <p className="text-sm text-[var(--ink-muted)] mt-1 flex items-center gap-1.5">
          <Info className="w-4 h-4 shrink-0" />
          {note || "Observational comparison across installed agents."}
        </p>
      </div>

      {agents.length > 0 && (
        <section className="panel-surface p-5 mb-6">
          <h2 className="text-base font-semibold mb-2">Side-by-Side Normalized Behaviour</h2>
          <EChart option={compareOption} height={250} />
          <div className="overflow-x-auto mt-4">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-[var(--ink-faint)] border-b border-[var(--border)]">
                  <th className="pb-2 font-medium">Agent</th>
                  <th className="pb-2 font-medium text-right">Sessions</th>
                  <th className="pb-2 font-medium text-right">Total Tokens</th>
                  <th className="pb-2 font-medium text-right">In:Out</th>
                  <th className="pb-2 font-medium text-right">Cache Share</th>
                  <th className="pb-2 font-medium text-right">Avg Duration</th>
                  <th className="pb-2 font-medium text-right">Tools/Sess</th>
                  <th className="pb-2 font-medium text-right">Errors/Retries</th>
                  <th className="pb-2 font-medium text-right">Cost/Sess</th>
                  <th className="pb-2 font-medium text-right">API-Equiv</th>
                </tr>
              </thead>
              <tbody>
                {agents.map((a) => (
                  <tr key={a.agentId} className="border-b border-[var(--border)] last:border-0">
                    <td className="py-2.5 font-medium">
                      <Link href={`/sessions?agent=${a.agentId}&range=all`} className="text-[var(--accent)] hover:underline">
                        {a.name}
                      </Link>
                    </td>
                    <td className="py-2.5 text-right num-tabular">{a.sessions}</td>
                    <td
                      className="py-2.5 text-right num-tabular"
                      title={a.summaryOnlyTokens > 0 ? "Includes source session totals without an input/output breakdown." : undefined}
                    >
                      {formatTokens(a.totalTokens)}
                      {a.summaryOnlyTokens > 0 && (
                        <span className="block text-[10px] text-[var(--ink-faint)]">
                          {formatTokens(a.summaryOnlyTokens)} summary-only
                        </span>
                      )}
                    </td>
                    <td className="py-2.5 text-right num-tabular">{a.inputOutputRatio ?? "Unavailable"}</td>
                    <td className="py-2.5 text-right num-tabular">{formatPct(a.cacheHitShare)}</td>
                    <td className="py-2.5 text-right num-tabular">{formatDurationMs(a.avgSessionDurationMs)}</td>
                    <td className="py-2.5 text-right num-tabular">{a.toolCallsPerSession}</td>
                    <td className="py-2.5 text-right num-tabular">{a.errors} / {a.retries}</td>
                    <td className="py-2.5 text-right num-tabular">{formatUsd(a.costPerSessionUsd)}</td>
                    <td className="py-2.5 text-right num-tabular font-semibold">{formatUsd(a.estimatedUsd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="panel-surface p-5">
        <div className="mb-3">
          <h2 className="text-base font-semibold">Adapter Compatibility Matrix</h2>
          <p className="text-xs text-[var(--ink-muted)]">
            Explicit capability telemetry across {matrix.length} registered adapters. Unavailable capabilities remain null and are never fabricated.
          </p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
                <th className="pb-2 pr-3 font-medium">Integration</th>
                {CAP_KEYS.map(([, label]) => (
                  <th key={label} className="pb-2 px-1.5 font-medium text-center">{label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {matrix.map((row) => (
                <tr key={row.agentId} className="border-b border-[var(--border)] last:border-0">
                  <td className="py-2 pr-3 font-medium whitespace-nowrap">{row.name}</td>
                  {CAP_KEYS.map(([key]) => {
                    const status = String(row.capabilities[key] || "unavailable");
                    return (
                      <td key={key} className="py-2 px-1 text-center">
                        <span className={`pastel-pill ${capBadgeClass(status)}`}>{status}</span>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </ShellFrame>
  );
}

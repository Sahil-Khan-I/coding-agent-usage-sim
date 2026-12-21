"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet, buildFilterQueryString } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";
import { EChart } from "@/components/EChart";

interface ModelRow {
  model: string;
  provider: string | null;
  tier: string;
  requests: number;
  inputTokens: number;
  outputTokens: number;
  cacheReadTokens: number;
  cacheWriteTokens: number;
  estimatedUsd: number;
}

export default function ModelsPage() {
  const { filters } = useGlobalFilters();
  const [models, setModels] = useState<ModelRow[]>([]);

  const load = useCallback(async () => {
    const qs = buildFilterQueryString(filters);
    const res = await apiGet<{ models: ModelRow[] }>(`/api/overview${qs}`);
    setModels(res.models);
  }, [filters]);

  useEffect(() => {
    load();
  }, [load]);

  const barOption = useMemo<EChartsOption>(() => {
    const top = models.slice(0, 10);
    return {
      tooltip: { trigger: "axis" },
      grid: { left: 140, right: 24, top: 16, bottom: 24 },
      xAxis: { type: "value", axisLabel: { formatter: "${value}", color: "#666c65", fontSize: 11 } },
      yAxis: {
        type: "category",
        inverse: true,
        data: top.map((m) => m.model),
        axisLabel: { color: "#666c65", fontSize: 11 },
      },
      series: [
        {
          name: "API-equivalent USD",
          type: "bar",
          data: top.map((m) => Number(m.estimatedUsd.toFixed(2))),
          itemStyle: { color: "#5b8e7d", borderRadius: [0, 4, 4, 0] },
        },
      ],
    };
  }, [models]);

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Models &amp; Providers</h1>
        <p className="text-sm text-[var(--ink-muted)] mt-1">
          Observed token and request distribution across model families and pricing tiers.
        </p>
      </div>

      <section className="panel-surface p-5 mb-6">
        <h2 className="text-base font-semibold mb-2">Top Models by API-Equivalent Valuation</h2>
        {models.length === 0 ? (
          <div className="py-8 text-sm text-[var(--ink-muted)]">No model usage recorded in this window.</div>
        ) : (
          <EChart option={barOption} height={Math.max(220, models.slice(0, 10).length * 32)} />
        )}
      </section>

      <section className="panel-surface overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-[var(--ink-faint)] border-b border-[var(--border)] bg-[var(--surface-raised)]">
                <th className="py-2.5 px-4 font-medium">Model</th>
                <th className="py-2.5 px-3 font-medium">Provider</th>
                <th className="py-2.5 px-3 font-medium">Tier</th>
                <th className="py-2.5 px-3 font-medium text-right">Requests</th>
                <th className="py-2.5 px-3 font-medium text-right">Input</th>
                <th className="py-2.5 px-3 font-medium text-right">Cache Read</th>
                <th className="py-2.5 px-3 font-medium text-right">Output</th>
                <th className="py-2.5 px-4 font-medium text-right">API-Equiv</th>
              </tr>
            </thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.model} className="border-b border-[var(--border)] last:border-0">
                  <td className="py-2.5 px-4 font-mono-tech text-xs font-semibold">{m.model}</td>
                  <td className="py-2.5 px-3 capitalize">{m.provider || "unknown"}</td>
                  <td className="py-2.5 px-3">
                    <span className="pastel-pill pill-lavender capitalize">{m.tier}</span>
                  </td>
                  <td className="py-2.5 px-3 text-right num-tabular">{m.requests.toLocaleString()}</td>
                  <td className="py-2.5 px-3 text-right num-tabular">{formatTokens(m.inputTokens)}</td>
                  <td className="py-2.5 px-3 text-right num-tabular">{formatTokens(m.cacheReadTokens)}</td>
                  <td className="py-2.5 px-3 text-right num-tabular">{formatTokens(m.outputTokens)}</td>
                  <td className="py-2.5 px-4 text-right num-tabular font-semibold">{formatUsd(m.estimatedUsd)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </ShellFrame>
  );
}

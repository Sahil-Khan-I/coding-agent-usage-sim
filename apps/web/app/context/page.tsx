"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { AlertTriangle, Info } from "lucide-react";
import { formatTokens } from "@agentscope/analytics";
import { apiGet } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";
import { EChart } from "@/components/EChart";

interface ContextResponse {
  methodologyNote: string;
  categories: Array<{ category: string; tokens: number; measured: boolean }>;
  windowSeries: Array<{ timestamp: string; uncachedInput: number; cachedContext: number; output: number }>;
  inefficiencies: Array<{ kind: string; severity: string; title: string; detail: string }>;
  repeatedFileReads: Array<{ sessionId: string; fileName: string; count: number }>;
}

export default function ContextPage() {
  const { filters } = useGlobalFilters();
  const [data, setData] = useState<ContextResponse | null>(null);

  const load = useCallback(async () => {
    const qs = filters.includeSimulated ? "?includeSimulated=true" : "";
    const res = await apiGet<ContextResponse>(`/api/context${qs}`);
    setData(res);
  }, [filters.includeSimulated]);

  useEffect(() => {
    load();
  }, [load]);

  const treemapOption = useMemo<EChartsOption>(() => {
    const cats = (data?.categories || []).filter((c) => c.tokens > 0);
    const colors = ["#7eb0c9", "#3d7a5a", "#d69458", "#8f7dc4"];
    return {
      tooltip: { formatter: "{b}: {c} tokens" },
      series: [
        {
          type: "treemap",
          roam: false,
          nodeClick: false,
          breadcrumb: { show: false },
          label: {
            show: true,
            formatter: (params: unknown) => {
              const p = params as { name: string; value: number };
              return `${p.name}\n${formatTokens(p.value)}`;
            },
          },
          data: cats.map((c, idx) => ({
            name: c.category,
            value: c.tokens,
            itemStyle: { color: colors[idx % colors.length] },
          })),
        },
      ],
    };
  }, [data]);

  const stackedOption = useMemo<EChartsOption>(() => {
    const ws = data?.windowSeries || [];
    return {
      tooltip: { trigger: "axis" },
      legend: { top: 0, textStyle: { color: "#666c65", fontSize: 11 } },
      grid: { left: 54, right: 16, top: 30, bottom: 24 },
      xAxis: { type: "category", data: ws.map((_, i) => `#${i + 1}`), axisLabel: { color: "#666c65", fontSize: 10 } },
      yAxis: {
        type: "value",
        splitLine: { lineStyle: { color: "#e0e3dc", type: "dashed" } },
        axisLabel: { color: "#666c65", fontSize: 10, formatter: (v: number) => (v >= 1000 ? `${Math.round(v / 1000)}K` : `${v}`) },
      },
      series: [
        { name: "Cached context", type: "bar", stack: "w", data: ws.map((x) => x.cachedContext), itemStyle: { color: "#7eb0c9" } },
        { name: "Uncached input", type: "bar", stack: "w", data: ws.map((x) => x.uncachedInput), itemStyle: { color: "#3d7a5a" } },
        { name: "Output", type: "bar", stack: "w", data: ws.map((x) => x.output), itemStyle: { color: "#d69458" } },
      ],
    };
  }, [data]);

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Context Profiler</h1>
        <p className="text-sm text-[var(--ink-muted)] mt-1 flex items-center gap-1.5">
          <Info className="w-4 h-4 shrink-0" />
          {data?.methodologyNote || "Inspect observed context composition and bloat patterns."}
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
        <section className="lg:col-span-5 panel-surface p-5">
          <h2 className="text-base font-semibold mb-2">Context Composition Treemap</h2>
          {!data || data.categories.every((c) => c.tokens === 0) ? (
            <div className="py-10 text-sm text-[var(--ink-muted)]">No token composition recorded yet.</div>
          ) : (
            <EChart option={treemapOption} height={260} />
          )}
        </section>

        <section className="lg:col-span-7 panel-surface p-5">
          <h2 className="text-base font-semibold mb-2">Stacked Context Window Across Turns</h2>
          {!data || data.windowSeries.length === 0 ? (
            <div className="py-10 text-sm text-[var(--ink-muted)]">No turn-level context window data available.</div>
          ) : (
            <EChart option={stackedOption} height={260} />
          )}
        </section>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <section className="lg:col-span-6 panel-surface p-5">
          <h2 className="text-base font-semibold mb-3">Detected Context Inefficiencies</h2>
          {!data || data.inefficiencies.length === 0 ? (
            <div className="text-sm text-[var(--ink-muted)]">No repeated file reads, compaction loops, or 100K+ spikes detected.</div>
          ) : (
            <div className="space-y-3">
              {data.inefficiencies.map((inf) => (
                <div key={inf.kind} className="p-3.5 rounded-xl bg-[var(--surface-inset)]">
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <span className="font-semibold text-sm flex items-center gap-1.5">
                      <AlertTriangle className="w-4 h-4 text-[#b45309]" />
                      {inf.title}
                    </span>
                    <span className={`pastel-pill ${inf.severity === "high" ? "pill-peach" : "pill-butter"}`}>
                      {inf.severity}
                    </span>
                  </div>
                  <p className="text-xs text-[var(--ink-muted)]">{inf.detail}</p>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="lg:col-span-6 panel-surface p-5">
          <h2 className="text-base font-semibold mb-3">Repeated File Reads (3+ per Session)</h2>
          {!data || data.repeatedFileReads.length === 0 ? (
            <div className="text-sm text-[var(--ink-muted)]">No repeated file read loops observed.</div>
          ) : (
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
                  <th className="pb-2 font-medium">File</th>
                  <th className="pb-2 font-medium">Session</th>
                  <th className="pb-2 font-medium text-right">Reads</th>
                </tr>
              </thead>
              <tbody>
                {data.repeatedFileReads.map((r, i) => (
                  <tr key={`${r.sessionId}-${r.fileName}-${i}`} className="border-b border-[var(--border)] last:border-0">
                    <td className="py-2 font-mono-tech font-medium">{r.fileName}</td>
                    <td className="py-2 font-mono-tech text-[var(--ink-muted)]">{r.sessionId}</td>
                    <td className="py-2 text-right num-tabular font-semibold">{r.count}x</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>
    </ShellFrame>
  );
}

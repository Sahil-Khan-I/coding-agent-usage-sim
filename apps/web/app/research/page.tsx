"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { Download } from "lucide-react";
import { apiGet } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";
import { EChart } from "@/components/EChart";

interface ResearchResponse {
  schemaVersion: string;
  methodology: string;
  collectionPeriod: { start: string | null; end: string | null };
  missingDataSummary: {
    totalEvents: number;
    missingInputTokens: number;
    missingMeasuredDuration: number;
    missingActualCost: number;
  };
  durationTokenCorrelationR: number | null;
  tokenDistribution: Array<{ bucket: string; sessions: number }>;
  workloadClusters: Array<{ cluster: string; sessions: number }>;
  scatter: Array<{ sessionId: string; agentId: string; durationSec: number; tokens: number; estimatedUsd: number }>;
}

export default function ResearchPage() {
  const { filters } = useGlobalFilters();
  const [data, setData] = useState<ResearchResponse | null>(null);

  const load = useCallback(async () => {
    const qs = filters.includeSimulated ? "?includeSimulated=true" : "";
    const res = await apiGet<ResearchResponse>(`/api/research${qs}`);
    setData(res);
  }, [filters.includeSimulated]);

  useEffect(() => {
    load();
  }, [load]);

  const histOption = useMemo<EChartsOption>(() => {
    const dist = data?.tokenDistribution || [];
    return {
      tooltip: { trigger: "axis" },
      grid: { left: 42, right: 16, top: 18, bottom: 28 },
      xAxis: { type: "category", data: dist.map((d) => d.bucket), axisLabel: { color: "#666c65", fontSize: 11 } },
      yAxis: { type: "value", splitLine: { lineStyle: { color: "#e0e3dc", type: "dashed" } } },
      series: [{ name: "Sessions", type: "bar", data: dist.map((d) => d.sessions), itemStyle: { color: "#8f7dc4", borderRadius: [4, 4, 0, 0] } }],
    };
  }, [data]);

  const scatterOption = useMemo<EChartsOption>(() => {
    const pts = data?.scatter || [];
    return {
      tooltip: {
        trigger: "item",
        formatter: (p: unknown) => {
          const item = (p as { data: [number, number, string] }).data;
          return `${item[2]}<br/>Duration: ${item[0]}s · Tokens: ${item[1].toLocaleString()}`;
        },
      },
      grid: { left: 68, right: 28, top: 32, bottom: 40 },
      xAxis: {
        type: "value",
        name: "Duration (s)",
        nameLocation: "middle",
        nameGap: 24,
        axisLabel: { color: "#666c65", fontSize: 10 },
      },
      yAxis: {
        type: "value",
        name: "Tokens",
        nameGap: 10,
        splitLine: { lineStyle: { color: "#e0e3dc", type: "dashed" } },
        axisLabel: { color: "#666c65", fontSize: 10, formatter: (v: number) => (v >= 1000 ? `${Math.round(v / 1000)}K` : `${v}`) },
      },
      series: [
        {
          type: "scatter",
          symbolSize: 8,
          data: pts.map((s) => [s.durationSec, s.tokens, s.sessionId]),
          itemStyle: { color: "#2c5e3f", opacity: 0.78 },
        },
      ],
    };
  }, [data]);

  const simSuffix = filters.includeSimulated ? "&includeSimulated=true" : "";

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="flex flex-wrap items-start justify-between gap-4 mb-6">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Research &amp; Experimentation</h1>
          <p className="text-sm text-[var(--ink-muted)] mt-1">{data?.methodology}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {(["csv", "json", "parquet"] as const).map((fmt) => (
            <a
              key={fmt}
              href={`/api/export?format=${fmt}${simSuffix}`}
              download={`agentscope-dataset.${fmt}`}
              className="btn-tactile text-xs uppercase"
            >
              <Download className="w-3.5 h-3.5" />
              Export {fmt}
            </a>
          ))}
        </div>
      </div>

      <section className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-6">
        <div className="panel-surface p-4">
          <div className="text-xs text-[var(--ink-muted)]">Schema Version</div>
          <div className="font-mono-tech text-sm font-semibold mt-1">{data?.schemaVersion || "—"}</div>
        </div>
        <div className="panel-surface p-4">
          <div className="text-xs text-[var(--ink-muted)]">Duration–Token Pearson r</div>
          <div className="text-xl font-semibold num-tabular mt-1">
            {data?.durationTokenCorrelationR !== null && data?.durationTokenCorrelationR !== undefined
              ? data.durationTokenCorrelationR
              : "Insufficient data"}
          </div>
        </div>
        <div className="panel-surface p-4">
          <div className="text-xs text-[var(--ink-muted)]">Events Missing Tokens</div>
          <div className="text-xl font-semibold num-tabular mt-1">
            {data ? `${data.missingDataSummary.missingInputTokens.toLocaleString()} / ${data.missingDataSummary.totalEvents.toLocaleString()}` : "—"}
          </div>
        </div>
        <div className="panel-surface p-4">
          <div className="text-xs text-[var(--ink-muted)]">Missing Duration</div>
          <div className="text-xl font-semibold num-tabular mt-1">
            {data ? data.missingDataSummary.missingMeasuredDuration.toLocaleString() : "—"}
          </div>
        </div>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
        <section className="lg:col-span-6 panel-surface p-5">
          <h2 className="text-base font-semibold mb-2">Session Token Consumption Distribution</h2>
          <EChart option={histOption} height={250} />
        </section>
        <section className="lg:col-span-6 panel-surface p-5">
          <h2 className="text-base font-semibold mb-2">Session Duration vs Token Consumption</h2>
          <EChart option={scatterOption} height={250} />
        </section>
      </div>

      <section className="panel-surface p-5">
        <h2 className="text-base font-semibold mb-3">Workload Clusters (Metadata-Based)</h2>
        <div className="flex flex-wrap gap-3">
          {(data?.workloadClusters || []).map((c) => (
            <div key={c.cluster} className="px-4 py-3 rounded-xl bg-[var(--surface-inset)]">
              <div className="text-xs text-[var(--ink-muted)]">{c.cluster}</div>
              <div className="text-xl font-semibold num-tabular mt-1">{c.sessions} sessions</div>
            </div>
          ))}
        </div>
      </section>
    </ShellFrame>
  );
}

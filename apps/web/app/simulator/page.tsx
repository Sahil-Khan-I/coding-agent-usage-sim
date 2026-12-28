"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { AlertTriangle, Check } from "lucide-react";
import { formatPct, formatUsd } from "@agentscope/analytics";
import { MODEL_PRICING_LIST } from "@agentscope/pricing";
import { apiPost, buildFilterQueryString } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";
import { EChart } from "@/components/EChart";

interface SimResult {
  disclaimer: string;
  observedVolume: {
    requests: number;
    inputTokens: number;
    outputTokens: number;
    cacheReadTokens: number;
    maxObservedContext: number;
    baselineEstimatedUsd: number;
  };
  policyResult: {
    simulatedTotalUsd: number;
    savingsUsd: number;
    savingsShare: number;
    buckets: Array<{
      bucket: string;
      targetModel: string;
      share: number;
      tokens: number;
      inputUsd: number;
      outputUsd: number;
      simulatedUsd: number;
      contextCompatible: boolean;
    }>;
    contextWarnings: string[];
  };
  whatIfSingleModel: Array<{
    modelId: string;
    displayName: string;
    provider: string;
    tier: string;
    contextWindow: number;
    contextCompatible: boolean;
    simulatedUsd: number;
    deltaUsd: number;
    taskSuccessRate: number | null;
    costPerSuccessfulTaskUsd: number | null;
  }>;
}

export default function SimulatorPage() {
  const { filters, linkWithFilters } = useGlobalFilters();
  const [simpleModel, setSimpleModel] = useState("gemini-2.5-flash");
  const [specializedModel, setSpecializedModel] = useState("deepseek-v3.2");
  const [frontierModel, setFrontierModel] = useState("claude-opus-4-6");

  const [migratedShare, setMigratedShare] = useState(1.0);
  const [simpleShare, setSimpleShare] = useState(0.60);
  const [specializedShare, setSpecializedShare] = useState(0.25);
  const [localShare, setLocalShare] = useState(0.0);
  const [fallbackRate, setFallbackRate] = useState(0.08);
  const [retryRate, setRetryRate] = useState(0.05);
  const [outputVariation, setOutputVariation] = useState(0.0);
  const [usageGrowth, setUsageGrowth] = useState(0.0);
  const [cacheOverride, setCacheOverride] = useState<string>("");

  const [evalModel, setEvalModel] = useState("gemini-2.5-flash");
  const [evalSuccess, setEvalSuccess] = useState("0.88");
  const [evalSaved, setEvalSaved] = useState(false);

  const [simResult, setSimResult] = useState<SimResult | null>(null);

  const runSim = useCallback(async () => {
    const res = await apiPost<SimResult>("/api/simulate", {
      simpleModel,
      specializedModel,
      frontierModel,
      localModel: "local-open-weight",
      simpleShare,
      specializedShare,
      localShare,
      migratedShare,
      outputVariation,
      fallbackRate,
      retryRate,
      usageGrowth,
      cacheHitOverride: cacheOverride !== "" ? Number(cacheOverride) : null,
      dateFrom: filters.dateFrom,
      dateTo: filters.dateTo,
      agentId: filters.agentId,
      projectId: filters.projectId,
      includeSimulated: Boolean(filters.includeSimulated),
    });
    setSimResult(res);
  }, [
    simpleModel, specializedModel, frontierModel, simpleShare, specializedShare, localShare,
    migratedShare, outputVariation, fallbackRate, retryRate, usageGrowth, cacheOverride, filters,
  ]);

  useEffect(() => {
    runSim();
  }, [runSim]);

  const saveEvaluation = async (e: React.FormEvent) => {
    e.preventDefault();
    const rate = Math.max(0.05, Math.min(1.0, Number(evalSuccess) || 0.8));
    await apiPost("/api/evaluations", { modelId: evalModel, taskSuccessRate: rate, sampleSize: 20 });
    setEvalSaved(true);
    setTimeout(() => setEvalSaved(false), 2000);
    runSim();
  };

  const chartOption = useMemo<EChartsOption>(() => {
    const list = (simResult?.whatIfSingleModel || []).slice(0, 10);
    return {
      tooltip: { trigger: "axis" },
      grid: { left: 145, right: 20, top: 14, bottom: 24 },
      xAxis: { type: "value", axisLabel: { formatter: "${value}", color: "var(--chart-label)", fontSize: 11 } },
      yAxis: { type: "category", inverse: true, data: list.map((m) => m.modelId), axisLabel: { color: "var(--chart-label)", fontSize: 11 } },
      series: [
        {
          name: "Simulated USD",
          type: "bar",
          data: list.map((m) => Number(m.simulatedUsd.toFixed(2))),
          itemStyle: { color: "#1f5c3a", borderRadius: [0, 4, 4, 0] },
        },
      ],
    };
  }, [simResult]);

  const frontierShare = Math.max(0, 1 - simpleShare - specializedShare - localShare);

  return (
    <ShellFrame onScanCompleted={runSim}>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Model Substitution Simulator</h1>
          <p className="text-sm text-[var(--ink-muted)] mt-1 flex items-center gap-1.5">
            <AlertTriangle className="w-4 h-4 shrink-0 text-[#b45309]" />
            {simResult?.disclaimer}
          </p>
        </div>
        <Link href={linkWithFilters("/local")} className="btn-tactile text-xs">
          Open Local vs Cloud Economics →
        </Link>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
        <section className="lg:col-span-5 panel-surface p-5 space-y-3.5">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-semibold">Hybrid Routing &amp; Workload Controls</h2>
            <span className="pastel-pill pill-lavender">Frontier: {Math.round(frontierShare * 100)}%</span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Inexpensive</span>
              <select value={simpleModel} onChange={(e) => setSimpleModel(e.target.value)} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                {MODEL_PRICING_LIST.map((m) => <option key={m.id} value={m.id}>{m.displayName}</option>)}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Open-weight API</span>
              <select value={specializedModel} onChange={(e) => setSpecializedModel(e.target.value)} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                {MODEL_PRICING_LIST.map((m) => <option key={m.id} value={m.id}>{m.displayName}</option>)}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Frontier</span>
              <select value={frontierModel} onChange={(e) => setFrontierModel(e.target.value)} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                {MODEL_PRICING_LIST.map((m) => <option key={m.id} value={m.id}>{m.displayName}</option>)}
              </select>
            </label>
          </div>

          {[
            ["Workload migrated", migratedShare, setMigratedShare, 0, 1, 0.05],
            ["Inexpensive model allocation", simpleShare, setSimpleShare, 0, 0.9, 0.01],
            ["Specialized open-weight allocation", specializedShare, setSpecializedShare, 0, 0.7, 0.01],
            ["Local inference allocation", localShare, setLocalShare, 0, 0.7, 0.01],
            ["Escalation to frontier rate", fallbackRate, setFallbackRate, 0, 0.4, 0.01],
            ["Additional retry rate", retryRate, setRetryRate, 0, 0.3, 0.01],
            ["Expected output variation", outputVariation, setOutputVariation, -0.3, 0.6, 0.05],
            ["Expected usage growth", usageGrowth, setUsageGrowth, -0.2, 1.0, 0.05],
          ].map(([label, val, setter, min, max, step]) => (
            <label key={String(label)} className="block text-xs">
              <div className="flex justify-between mb-0.5">
                <span className="text-[var(--ink-muted)]">{String(label)}</span>
                <span className="font-mono-tech font-semibold">
                  {(val as number) > 0 && (String(label).includes("variation") || String(label).includes("growth")) ? "+" : ""}
                  {Math.round((val as number) * 100)}%
                </span>
              </div>
              <input
                type="range"
                min={min as number}
                max={max as number}
                step={step as number}
                value={val as number}
                onChange={(e) => (setter as (v: number) => void)(Number(e.target.value))}
                className="w-full accent-[var(--accent)]"
              />
            </label>
          ))}

          <label className="block text-xs">
            <span className="text-[var(--ink-muted)] block mb-1">Override cache hit rate (0.0–0.98, optional)</span>
            <input
              value={cacheOverride}
              onChange={(e) => setCacheOverride(e.target.value)}
              placeholder="Leave empty to use observed cache hit rate"
              className="w-full px-2.5 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]"
            />
          </label>
        </section>

        <section className="lg:col-span-7 panel-surface p-5 min-w-0">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-4 pb-4 border-b border-[var(--border)]">
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Observed Baseline</div>
              <div className="text-2xl font-semibold num-tabular">
                {simResult?.observedVolume.baselineEstimatedUsd === 0 ? "Unpriced" : formatUsd(simResult?.observedVolume.baselineEstimatedUsd)}
              </div>
            </div>
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Hybrid Policy Total</div>
              <div className="text-2xl font-semibold num-tabular">{formatUsd(simResult?.policyResult.simulatedTotalUsd)}</div>
            </div>
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Hypothetical Delta</div>
              <div className="text-2xl font-semibold num-tabular text-[var(--accent)]">
                {simResult?.observedVolume.baselineEstimatedUsd === 0
                  ? "N/A (unpriced baseline)"
                  : `${formatUsd(simResult?.policyResult.savingsUsd)} (${formatPct(simResult?.policyResult.savingsShare)})`}
              </div>
            </div>
          </div>

          {simResult?.policyResult.contextWarnings && simResult.policyResult.contextWarnings.length > 0 && (
            <div className="mb-4 p-3 rounded-lg bg-[var(--butter)] text-[var(--butter-ink)] text-xs">
              {simResult.policyResult.contextWarnings.map((w) => <div key={w}>{w}</div>)}
            </div>
          )}

          <div className="overflow-x-auto mb-5">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
                  <th className="pb-2 font-medium">Bucket</th>
                  <th className="pb-2 font-medium">Model</th>
                  <th className="pb-2 font-medium text-right">Share</th>
                  <th className="pb-2 font-medium text-right">In / Out Est.</th>
                  <th className="pb-2 font-medium text-right">Total</th>
                </tr>
              </thead>
              <tbody>
                {(simResult?.policyResult.buckets || []).map((b) => (
                  <tr key={b.bucket} className="border-b border-[var(--border)] last:border-0">
                    <td className="py-2 font-medium">{b.bucket}</td>
                    <td className="py-2 font-mono-tech">{b.targetModel}</td>
                    <td className="py-2 text-right num-tabular">{Math.round(b.share * 100)}%</td>
                    <td className="py-2 text-right num-tabular text-[var(--ink-muted)]">
                      {formatUsd(b.inputUsd)} / {formatUsd(b.outputUsd)}
                    </td>
                    <td className="py-2 text-right num-tabular font-semibold">{formatUsd(b.simulatedUsd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h3 className="text-sm font-semibold mb-2">Single-Model Replay Comparison</h3>
          <EChart option={chartOption} height={220} />
        </section>
      </div>

      {/* User Evaluation Success Rates & Full Model Matrix */}
      <section className="panel-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <div>
            <h2 className="text-base font-semibold">Side-by-Side Comparison &amp; Evaluation Cost per Successful Task</h2>
            <p className="text-xs text-[var(--ink-muted)]">
              Max observed request context: {(simResult?.observedVolume.maxObservedContext || 0).toLocaleString()} tokens. Enter measured task success rates to estimate cost per successful task.
            </p>
          </div>
          <form onSubmit={saveEvaluation} className="flex flex-wrap items-center gap-2 text-xs">
            <select value={evalModel} onChange={(e) => setEvalModel(e.target.value)} className="px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
              {MODEL_PRICING_LIST.map((m) => <option key={m.id} value={m.id}>{m.id}</option>)}
            </select>
            <input type="number" step="0.01" min="0.05" max="1" value={evalSuccess} onChange={(e) => setEvalSuccess(e.target.value)} className="w-20 px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            <button type="submit" className="btn-tactile btn-tactile-primary text-xs">
              {evalSaved ? <Check className="w-3.5 h-3.5" /> : null}
              Set Success Rate
            </button>
          </form>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
                <th className="pb-2 font-medium">Model</th>
                <th className="pb-2 font-medium">Provider</th>
                <th className="pb-2 font-medium text-right">Context Window</th>
                <th className="pb-2 font-medium text-right">Simulated Spend</th>
                <th className="pb-2 font-medium text-right">vs Baseline</th>
                <th className="pb-2 font-medium text-right">Success Rate</th>
                <th className="pb-2 font-medium text-right">Est. $/Success</th>
              </tr>
            </thead>
            <tbody>
              {(simResult?.whatIfSingleModel || []).map((m) => (
                <tr key={m.modelId} className="border-b border-[var(--border)] last:border-0">
                  <td className="py-2 font-mono-tech font-medium">{m.modelId}</td>
                  <td className="py-2 capitalize">{m.provider}</td>
                  <td className="py-2 text-right num-tabular">
                    {m.contextWindow.toLocaleString()}{" "}
                    {!m.contextCompatible && <span className="pastel-pill pill-peach ml-1">Exceeds</span>}
                  </td>
                  <td className="py-2 text-right num-tabular font-semibold">{formatUsd(m.simulatedUsd)}</td>
                  <td className="py-2 text-right num-tabular">{m.deltaUsd >= 0 ? `+${formatUsd(m.deltaUsd)}` : formatUsd(m.deltaUsd)}</td>
                  <td className="py-2 text-right num-tabular">{m.taskSuccessRate !== null ? `${Math.round(m.taskSuccessRate * 100)}%` : "Unavailable"}</td>
                  <td className="py-2 text-right num-tabular font-semibold">{m.costPerSuccessfulTaskUsd !== null ? `$${m.costPerSuccessfulTaskUsd.toFixed(4)}` : "Unavailable"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </ShellFrame>
  );
}

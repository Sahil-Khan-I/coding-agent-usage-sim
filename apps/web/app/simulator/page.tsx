"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { AlertTriangle, Cpu } from "lucide-react";
import { formatPct, formatTokens, formatUsd } from "@agentscope/analytics";
import { MODEL_PRICING_LIST } from "@agentscope/pricing";
import { computeLocalEconomics } from "@agentscope/simulator";
import { apiPost } from "@/lib/api";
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
    baselineEstimatedUsd: number;
  };
  policyResult: {
    simulatedTotalUsd: number;
    savingsUsd: number;
    savingsShare: number;
    buckets: Array<{ bucket: string; targetModel: string; share: number; tokens: number; simulatedUsd: number }>;
  };
  whatIfSingleModel: Array<{
    modelId: string;
    displayName: string;
    provider: string;
    tier: string;
    simulatedUsd: number;
    deltaUsd: number;
  }>;
}

export default function SimulatorPage() {
  const { filters } = useGlobalFilters();
  const [simpleModel, setSimpleModel] = useState("gemini-2.5-flash");
  const [specializedModel, setSpecializedModel] = useState("deepseek-v3.2");
  const [frontierModel, setFrontierModel] = useState("claude-opus-4-6");
  const [simpleShare, setSimpleShare] = useState(0.45);
  const [specializedShare, setSpecializedShare] = useState(0.15);
  const [localShare, setLocalShare] = useState(0.10);
  const [fallbackRate, setFallbackRate] = useState(0.08);
  const [retryRate, setRetryRate] = useState(0.05);
  const [simResult, setSimResult] = useState<SimResult | null>(null);

  // Local inference economics calculator state
  const [hwName, setHwName] = useState("Mac Studio M3 Ultra 96GB");
  const [vramGb, setVramGb] = useState(96);
  const [paramsB, setParamsB] = useState(32);
  const [quantBits, setQuantBits] = useState(4);
  const [hwCost, setHwCost] = useState(3999);
  const [amortMonths, setAmortMonths] = useState(36);
  const [hoursDay, setHoursDay] = useState(6);
  const [watts, setWatts] = useState(140);
  const [elecKwh, setElecKwh] = useState(0.16);
  const [measuredTps, setMeasuredTps] = useState<string>("");

  const runSim = useCallback(async () => {
    const res = await apiPost<SimResult>("/api/simulate", {
      simpleModel,
      specializedModel,
      frontierModel,
      localModel: "local-open-weight",
      simpleShare,
      specializedShare,
      localShare,
      fallbackRate,
      retryRate,
      includeSimulated: Boolean(filters.includeSimulated),
    });
    setSimResult(res);
  }, [
    simpleModel,
    specializedModel,
    frontierModel,
    simpleShare,
    specializedShare,
    localShare,
    fallbackRate,
    retryRate,
    filters.includeSimulated,
  ]);

  useEffect(() => {
    runSim();
  }, [runSim]);

  const dailyTokAvg = simResult
    ? Math.round(
        (simResult.observedVolume.inputTokens +
          simResult.observedVolume.outputTokens +
          simResult.observedVolume.cacheReadTokens) /
          30
      )
    : 500_000;

  const localEcon = useMemo(
    () =>
      computeLocalEconomics({
        hardwareName: hwName,
        vramOrMemoryGb: vramGb,
        modelParamsB: paramsB,
        quantBits,
        hardwareCostUsd: hwCost,
        amortizationMonths: amortMonths,
        utilizationHoursPerDay: hoursDay,
        systemWatts: watts,
        electricityUsdPerKwh: elecKwh,
        measuredTokensPerSec: measuredTps ? Number(measuredTps) : null,
        dailyTokens: dailyTokAvg,
        baselineApiUsdPerMonth: simResult?.observedVolume.baselineEstimatedUsd || 100,
      }),
    [hwName, vramGb, paramsB, quantBits, hwCost, amortMonths, hoursDay, watts, elecKwh, measuredTps, dailyTokAvg, simResult]
  );

  const chartOption = useMemo<EChartsOption>(() => {
    const list = (simResult?.whatIfSingleModel || []).slice(0, 10);
    return {
      tooltip: { trigger: "axis" },
      grid: { left: 135, right: 20, top: 14, bottom: 24 },
      xAxis: { type: "value", axisLabel: { formatter: "${value}", color: "#666c65", fontSize: 11 } },
      yAxis: { type: "category", inverse: true, data: list.map((m) => m.modelId), axisLabel: { color: "#666c65", fontSize: 11 } },
      series: [
        {
          name: "Simulated USD",
          type: "bar",
          data: list.map((m) => Number(m.simulatedUsd.toFixed(2))),
          itemStyle: { color: "#3d7a5a", borderRadius: [0, 4, 4, 0] },
        },
      ],
    };
  }, [simResult]);

  return (
    <ShellFrame onScanCompleted={runSim}>
      <div className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Model Substitution &amp; Local Economics</h1>
        <p className="text-sm text-[var(--ink-muted)] mt-1 flex items-center gap-1.5">
          <AlertTriangle className="w-4 h-4 shrink-0 text-[#b45309]" />
          {simResult?.disclaimer || "Cost simulation replays observed token distributions against alternative model prices."}
        </p>
      </div>

      {/* Routing Policy Simulator */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-8">
        <section className="lg:col-span-5 panel-surface p-5 space-y-4">
          <h2 className="text-base font-semibold">Routing Policy Controls</h2>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Simple tier</span>
              <select
                value={simpleModel}
                onChange={(e) => setSimpleModel(e.target.value)}
                className="w-full px-2 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)]"
              >
                {MODEL_PRICING_LIST.map((m) => (
                  <option key={m.id} value={m.id}>{m.displayName}</option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Specialized</span>
              <select
                value={specializedModel}
                onChange={(e) => setSpecializedModel(e.target.value)}
                className="w-full px-2 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)]"
              >
                {MODEL_PRICING_LIST.map((m) => (
                  <option key={m.id} value={m.id}>{m.displayName}</option>
                ))}
              </select>
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Frontier</span>
              <select
                value={frontierModel}
                onChange={(e) => setFrontierModel(e.target.value)}
                className="w-full px-2 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)]"
              >
                {MODEL_PRICING_LIST.map((m) => (
                  <option key={m.id} value={m.id}>{m.displayName}</option>
                ))}
              </select>
            </label>
          </div>

          {[
            ["Simple / light share", simpleShare, setSimpleShare, 0.9],
            ["Specialized model share", specializedShare, setSpecializedShare, 0.7],
            ["Local inference share", localShare, setLocalShare, 0.7],
            ["Fallback to frontier rate", fallbackRate, setFallbackRate, 0.4],
            ["Additional retry rate", retryRate, setRetryRate, 0.3],
          ].map(([label, val, setter, max]) => (
            <label key={String(label)} className="block text-xs">
              <div className="flex justify-between mb-1">
                <span className="text-[var(--ink-muted)]">{String(label)}</span>
                <span className="font-mono-tech font-semibold">{Math.round((val as number) * 100)}%</span>
              </div>
              <input
                type="range"
                min={0}
                max={max as number}
                step={0.01}
                value={val as number}
                onChange={(e) => (setter as (v: number) => void)(Number(e.target.value))}
                className="w-full accent-[var(--accent)]"
              />
            </label>
          ))}
        </section>

        <section className="lg:col-span-7 panel-surface p-5">
          <div className="grid grid-cols-3 gap-3 mb-5 pb-4 border-b border-[var(--border)]">
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Observed Baseline</div>
              <div className="text-2xl font-semibold num-tabular">{formatUsd(simResult?.observedVolume.baselineEstimatedUsd)}</div>
            </div>
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Routed Policy Total</div>
              <div className="text-2xl font-semibold num-tabular">{formatUsd(simResult?.policyResult.simulatedTotalUsd)}</div>
            </div>
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Simulated Savings</div>
              <div className="text-2xl font-semibold num-tabular text-[var(--accent)]">
                {formatUsd(simResult?.policyResult.savingsUsd)} ({formatPct(simResult?.policyResult.savingsShare)})
              </div>
            </div>
          </div>

          <h3 className="text-sm font-semibold mb-2">Single-Model Replay Comparison (Full Observed Volume)</h3>
          <EChart option={chartOption} height={240} />
        </section>
      </div>

      {/* Local Model Economics Calculator */}
      <section className="panel-surface p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div>
            <h2 className="text-base font-semibold flex items-center gap-2">
              <Cpu className="w-4 h-4" />
              Local Inference Hardware Economics
            </h2>
            <p className="text-xs text-[var(--ink-muted)]">
              Separates measured throughput (when supplied) from theoretical memory &amp; speed estimates.
            </p>
          </div>
          <span className={`pastel-pill ${localEcon.throughputSource === "measured" ? "pill-sage" : "pill-butter"}`}>
            Throughput: {localEcon.throughputSource} ({localEcon.tokensPerSecUsed} tok/s)
          </span>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 text-xs mb-5">
          <label className="space-y-1">
            <span className="text-[var(--ink-muted)] block">Hardware</span>
            <input value={hwName} onChange={(e) => setHwName(e.target.value)} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--ink-muted)] block">VRAM / Unified (GB)</span>
            <input type="number" value={vramGb} onChange={(e) => setVramGb(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--ink-muted)] block">Model Size (B params)</span>
            <input type="number" value={paramsB} onChange={(e) => setParamsB(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--ink-muted)] block">Quantization (bits)</span>
            <input type="number" value={quantBits} onChange={(e) => setQuantBits(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--ink-muted)] block">Measured tok/s (optional)</span>
            <input value={measuredTps} onChange={(e) => setMeasuredTps(e.target.value)} placeholder="Leave empty to estimate" className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--ink-muted)] block">Hardware Cost (USD)</span>
            <input type="number" value={hwCost} onChange={(e) => setHwCost(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--ink-muted)] block">Amortization (months)</span>
            <input type="number" value={amortMonths} onChange={(e) => setAmortMonths(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--ink-muted)] block">Hours / day</span>
            <input type="number" value={hoursDay} onChange={(e) => setHoursDay(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--ink-muted)] block">System Watts</span>
            <input type="number" value={watts} onChange={(e) => setWatts(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
          </label>
          <label className="space-y-1">
            <span className="text-[var(--ink-muted)] block">Electricity ($/kWh)</span>
            <input type="number" step="0.01" value={elecKwh} onChange={(e) => setElecKwh(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
          </label>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 p-4 rounded-xl bg-[var(--surface-inset)]">
          <div>
            <div className="text-xs text-[var(--ink-muted)]">Memory Requirement</div>
            <div className="text-lg font-semibold num-tabular">
              {localEcon.estimatedMemoryGb} GB ({localEcon.fitsInMemory ? "Fits" : "Exceeds VRAM"})
            </div>
          </div>
          <div>
            <div className="text-xs text-[var(--ink-muted)]">Electricity / mo</div>
            <div className="text-lg font-semibold num-tabular">${localEcon.monthlyElectricityUsd.toFixed(2)}</div>
          </div>
          <div>
            <div className="text-xs text-[var(--ink-muted)]">Amortization / mo</div>
            <div className="text-lg font-semibold num-tabular">${localEcon.monthlyAmortizationUsd.toFixed(2)}</div>
          </div>
          <div>
            <div className="text-xs text-[var(--ink-muted)]">Local Cost / 1M Tokens</div>
            <div className="text-lg font-semibold num-tabular">
              {localEcon.costPerMillionTokensUsd !== null ? `$${localEcon.costPerMillionTokensUsd.toFixed(3)}` : "—"}
            </div>
          </div>
          <div>
            <div className="text-xs text-[var(--ink-muted)]">Break-even vs API</div>
            <div className="text-lg font-semibold num-tabular">
              {localEcon.breakEvenMonths !== null ? `${localEcon.breakEvenMonths} months` : "N/A"}
            </div>
          </div>
        </div>
      </section>
    </ShellFrame>
  );
}

"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { Cpu, Upload } from "lucide-react";
import { apiGet, apiPost } from "@/lib/api";
import { ShellFrame } from "@/components/ShellFrame";
import { EChart } from "@/components/EChart";

interface LocalEconResponse {
  serverName: string;
  hardwareMode: string;
  throughputMeasured: boolean;
  measuredInputTps: number | null;
  measuredOutputTps: number | null;
  monthlyElectricityUsd: number;
  monthlyHardwareDepreciationUsd: number;
  monthlyMaintenanceAndHostingUsd: number;
  monthlyOwnershipUsd: number;
  annualExpenditureUsd: number;
  costPerInferenceHourUsd: number;
  costPer1MTokensUsd: number | null;
  paybackMonths: number | null;
  monthlySavingsVsCloudUsd: number;
  breakEvenCurve: Array<{ monthlyTokensMillions: number; localOwnershipUsd: number; cloudApiUsd: number }>;
}

interface BenchmarkRow {
  id: string;
  server_name: string;
  model_id: string;
  hardware_name: string;
  input_tps: number;
  output_tps: number;
  watts: number | null;
  measured_at: string;
}

interface SystemInfo {
  os: string;
  chip: string;
  appleSilicon: boolean;
  memoryGb: number | null;
  storageFreeGb: number | null;
  detectedEngines: Array<{ id: string; name: string; status: string }>;
}

export default function LocalEconomicsPage() {
  const [sysInfo, setSysInfo] = useState<SystemInfo | null>(null);
  const [serverName, setServerName] = useState("Ollama");
  const [hardwareMode, setHardwareMode] = useState("existing_hardware");
  const [purchaseUsd, setPurchaseUsd] = useState(3999);
  const [deprMonths, setDeprMonths] = useState(36);
  const [elecKwh, setElecKwh] = useState(0.16);
  const [watts, setWatts] = useState(140);
  const [gpuRentalHr, setGpuRentalHr] = useState(1.25);
  const [measInTps, setMeasInTps] = useState("680");
  const [measOutTps, setMeasOutTps] = useState("52");
  const [hoursDay, setHoursDay] = useState(6);
  const [maintMo, setMaintMo] = useState(0);
  const [hostingMo, setHostingMo] = useState(0);
  const [monthlyInTok, setMonthlyInTok] = useState(25_000_000);
  const [monthlyOutTok, setMonthlyOutTok] = useState(3_000_000);
  const [cloudRefUsd, setCloudRefUsd] = useState(180);

  const [res, setRes] = useState<LocalEconResponse | null>(null);
  const [benchmarks, setBenchmarks] = useState<BenchmarkRow[]>([]);

  const compute = useCallback(async () => {
    const out = await apiPost<LocalEconResponse>("/api/local/economics", {
      serverName,
      hardwareMode,
      hardwarePurchaseUsd: purchaseUsd,
      depreciationMonths: deprMonths,
      electricityUsdPerKwh: elecKwh,
      systemWatts: watts,
      gpuRentalUsdPerHr: gpuRentalHr,
      measuredInputTps: measInTps ? Number(measInTps) : null,
      measuredOutputTps: measOutTps ? Number(measOutTps) : null,
      utilizationHoursPerDay: hoursDay,
      maintenanceMonthlyUsd: maintMo,
      hostingMonthlyUsd: hostingMo,
      monthlyInputTokens: monthlyInTok,
      monthlyOutputTokens: monthlyOutTok,
      cloudReferenceUsdPerMonth: cloudRefUsd,
    });
    setRes(out);
  }, [
    serverName, hardwareMode, purchaseUsd, deprMonths, elecKwh, watts, gpuRentalHr,
    measInTps, measOutTps, hoursDay, maintMo, hostingMo, monthlyInTok, monthlyOutTok, cloudRefUsd,
  ]);

  const loadBenchmarks = useCallback(async () => {
    const b = await apiGet<{ benchmarks: BenchmarkRow[] }>("/api/local/benchmarks");
    setBenchmarks(b.benchmarks);
  }, []);

  useEffect(() => {
    compute();
  }, [compute]);

  useEffect(() => {
    loadBenchmarks();
    apiGet<SystemInfo>("/api/system").then(setSysInfo).catch(() => {});
  }, [loadBenchmarks]);

  const importBenchmark = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      const obj = JSON.parse(await f.text()) as Record<string, unknown>;
      await apiPost("/api/local/benchmarks", {
        id: String(obj.id || `bench_${Date.now()}`),
        serverName: String(obj.serverName || serverName),
        modelId: String(obj.modelId || "qwen3-coder-32b"),
        hardwareName: String(obj.hardwareName || "Local Workstation"),
        inputTps: Number(obj.inputTps || 0),
        outputTps: Number(obj.outputTps || 0),
        watts: obj.watts ? Number(obj.watts) : watts,
      });
      if (obj.inputTps) setMeasInTps(String(obj.inputTps));
      if (obj.outputTps) setMeasOutTps(String(obj.outputTps));
      loadBenchmarks();
    } catch {
      // ignore invalid json
    }
  };

  const curveOption = useMemo<EChartsOption>(() => {
    const curve = res?.breakEvenCurve || [];
    return {
      tooltip: { trigger: "axis" },
      legend: { top: 0, textStyle: { color: "var(--chart-label)", fontSize: 11 } },
      grid: { left: 54, right: 16, top: 30, bottom: 28 },
      xAxis: { type: "category", data: curve.map((c) => `${c.monthlyTokensMillions}M`), axisLabel: { color: "var(--chart-label)", fontSize: 11 } },
      yAxis: { type: "value", axisLabel: { formatter: "${value}", color: "var(--chart-label)", fontSize: 11 }, splitLine: { lineStyle: { color: "var(--chart-grid)", type: "dashed" } } },
      series: [
        { name: "Local Ownership ($/mo)", type: "line", smooth: true, data: curve.map((c) => c.localOwnershipUsd), itemStyle: { color: "#1f5c3a" } },
        { name: "Cloud API Equivalent ($/mo)", type: "line", smooth: true, data: curve.map((c) => c.cloudApiUsd), itemStyle: { color: "#dc8566" } },
      ],
    };
  }, [res]);

  return (
    <ShellFrame>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="font-editorial text-3xl font-semibold tracking-tight">Local vs Cloud Inference Economics</h1>
          <p className="text-sm text-[var(--ink-muted)] mt-1">
            Compare Ollama, LM Studio, llama.cpp, MLX, and vLLM against cloud API expenditure. Never uses theoretical GPU FLOPS as measured throughput.
          </p>
        </div>
        <label className="btn-tactile text-xs cursor-pointer">
          <Upload className="w-3.5 h-3.5" />
          Import Benchmark JSON
          <input type="file" accept=".json" onChange={importBenchmark} className="hidden" />
        </label>
      </div>

      {sysInfo && (
        <section className="panel-surface p-4 mb-6 flex flex-wrap items-center justify-between gap-3 text-xs">
          <div className="flex flex-wrap items-center gap-3">
            <span className="pastel-pill pill-mint">{sysInfo.appleSilicon ? "Apple Silicon detected" : "Local system"}</span>
            <span className="font-semibold">{sysInfo.chip}</span>
            <span className="text-[var(--ink-muted)]">
              {sysInfo.memoryGb ? `${sysInfo.memoryGb} GB unified memory` : ""} · {sysInfo.os}
              {sysInfo.storageFreeGb ? ` · ${sysInfo.storageFreeGb} GB free` : ""}
            </span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {sysInfo.detectedEngines.length > 0 ? (
              sysInfo.detectedEngines.map((eng) => (
                <span key={eng.id} className="pastel-pill pill-sky">{eng.name} detected</span>
              ))
            ) : (
              <span className="text-[var(--ink-faint)]">No local runtime binary detected</span>
            )}
          </div>
        </section>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
        <section className="lg:col-span-5 panel-surface p-5 space-y-3 text-xs">
          <h2 className="text-base font-semibold flex items-center gap-2">
            <Cpu className="w-4 h-4" />
            Hardware &amp; Inference Runtime
          </h2>

          <div className="grid grid-cols-2 gap-2.5">
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Inference Server</span>
              <select value={serverName} onChange={(e) => setServerName(e.target.value)} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                {["Ollama", "LM Studio", "llama.cpp", "MLX", "vLLM", "Custom Local Server"].map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
            </label>

            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Hardware Ownership</span>
              <select value={hardwareMode} onChange={(e) => setHardwareMode(e.target.value)} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                <option value="existing_hardware">Existing hardware ($0 capex)</option>
                <option value="dedicated_purchase">Purchased for inference</option>
                <option value="rented_gpu">Rented GPU instance</option>
              </select>
            </label>

            {hardwareMode === "dedicated_purchase" && (
              <>
                <label className="space-y-1">
                  <span className="text-[var(--ink-muted)] block">Purchase Price ($)</span>
                  <input type="number" value={purchaseUsd} onChange={(e) => setPurchaseUsd(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
                </label>
                <label className="space-y-1">
                  <span className="text-[var(--ink-muted)] block">Depreciation (months)</span>
                  <input type="number" value={deprMonths} onChange={(e) => setDeprMonths(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
                </label>
              </>
            )}

            {hardwareMode === "rented_gpu" && (
              <label className="space-y-1 col-span-2">
                <span className="text-[var(--ink-muted)] block">GPU Rental Price ($/hr)</span>
                <input type="number" step="0.05" value={gpuRentalHr} onChange={(e) => setGpuRentalHr(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
              </label>
            )}

            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Measured Input tok/s</span>
              <input value={measInTps} onChange={(e) => setMeasInTps(e.target.value)} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Measured Output tok/s</span>
              <input value={measOutTps} onChange={(e) => setMeasOutTps(e.target.value)} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Avg Power (Watts)</span>
              <input type="number" value={watts} onChange={(e) => setWatts(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Electricity ($/kWh)</span>
              <input type="number" step="0.01" value={elecKwh} onChange={(e) => setElecKwh(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Utilization (hrs/day)</span>
              <input type="number" value={hoursDay} onChange={(e) => setHoursDay(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Cloud API Baseline ($/mo)</span>
              <input type="number" value={cloudRefUsd} onChange={(e) => setCloudRefUsd(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Maintenance ($/mo)</span>
              <input type="number" value={maintMo} onChange={(e) => setMaintMo(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Hosting ($/mo)</span>
              <input type="number" value={hostingMo} onChange={(e) => setHostingMo(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Monthly Input Tokens</span>
              <input type="number" value={monthlyInTok} onChange={(e) => setMonthlyInTok(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            </label>
            <label className="space-y-1">
              <span className="text-[var(--ink-muted)] block">Monthly Output Tokens</span>
              <input type="number" value={monthlyOutTok} onChange={(e) => setMonthlyOutTok(Number(e.target.value))} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
            </label>
          </div>
        </section>

        <section className="lg:col-span-7 panel-surface p-5">
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mb-5 pb-4 border-b border-[var(--border)]">
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Monthly Ownership</div>
              <div className="text-2xl font-semibold num-tabular">${res ? res.monthlyOwnershipUsd.toFixed(2) : "—"}</div>
              <div className="text-[11px] text-[var(--ink-faint)]">Annual: ${res ? res.annualExpenditureUsd.toFixed(2) : "—"}</div>
            </div>
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Cost / 1M Tokens · Hour</div>
              <div className="text-2xl font-semibold num-tabular">
                {res?.costPer1MTokensUsd !== null && res?.costPer1MTokensUsd !== undefined ? `$${res.costPer1MTokensUsd.toFixed(3)}` : "—"}
              </div>
              <div className="text-[11px] text-[var(--ink-faint)]">
                ${res ? res.costPerInferenceHourUsd.toFixed(3) : "—"}/inference hr
              </div>
            </div>
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Payback / Savings vs API</div>
              <div className="text-2xl font-semibold num-tabular text-[var(--accent)]">
                {res?.paybackMonths ? `${res.paybackMonths} mo` : `$${res ? res.monthlySavingsVsCloudUsd.toFixed(2) : "—"}/mo`}
              </div>
              <div className="text-[11px] text-[var(--ink-faint)]">
                {res?.throughputMeasured ? "Using measured tok/s" : "No throughput benchmark entered"}
              </div>
            </div>
          </div>

          <h3 className="text-sm font-semibold mb-2">Local vs Cloud API Break-Even by Monthly Token Volume</h3>
          <EChart option={curveOption} height={240} />
        </section>
      </div>

      {benchmarks.length > 0 && (
        <section className="panel-surface p-5">
          <h2 className="text-base font-semibold mb-3">Imported Measured Benchmarks</h2>
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
                <th className="pb-2 font-medium">Server</th>
                <th className="pb-2 font-medium">Model</th>
                <th className="pb-2 font-medium">Hardware</th>
                <th className="pb-2 font-medium text-right">In tok/s</th>
                <th className="pb-2 font-medium text-right">Out tok/s</th>
              </tr>
            </thead>
            <tbody>
              {benchmarks.map((b) => (
                <tr key={b.id} className="border-b border-[var(--border)] last:border-0">
                  <td className="py-2 font-medium">{b.server_name}</td>
                  <td className="py-2 font-mono-tech">{b.model_id}</td>
                  <td className="py-2 text-[var(--ink-muted)]">{b.hardware_name}</td>
                  <td className="py-2 text-right num-tabular">{b.input_tps}</td>
                  <td className="py-2 text-right num-tabular">{b.output_tps}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </ShellFrame>
  );
}

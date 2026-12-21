"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ShieldCheck, AlertTriangle } from "lucide-react";
import { formatPct } from "@agentscope/analytics";
import { apiGet } from "@/lib/api";
import { ShellFrame } from "@/components/ShellFrame";

interface DataQualityResponse {
  provenanceLegend: Array<{ category: string; description: string }>;
  pricingRegistry: { version: string; updatedAt: string; modelsCount: number; customPricesCount: number };
  lastScan: { run_id: string; status: string; events_processed: number; unsupported_records: number; elapsed_ms: number; started_at: string } | null;
  coverage: {
    totalEvents: number;
    tokenizedRequests: number;
    pricedRequests: number;
    pricedShare: number | null;
    earliestTimestamp: string | null;
    latestTimestamp: string | null;
    fieldAvailability: Record<string, number>;
  };
  confidenceBreakdown: Array<{ confidence: string; requests: number }>;
  unknownModels: Array<{ model: string; requests: number; tokens: number }>;
  agents: Array<{ agentId: string; name: string; detected: boolean; enabled: boolean }>;
}

export default function DataQualityPage() {
  const [data, setData] = useState<DataQualityResponse | null>(null);

  const load = useCallback(async () => {
    const res = await apiGet<DataQualityResponse>("/api/data-quality");
    setData(res);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const cov = data?.coverage;

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Data Quality &amp; Provenance</h1>
        <p className="text-sm text-[var(--ink-muted)] mt-1">
          Transparency into pricing coverage, missing token telemetry, unrecognized models, and parser status. Missing data never becomes zero.
        </p>
      </div>

      {/* Coverage Strip */}
      <section className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-6">
        <div className="panel-surface p-4">
          <div className="text-xs text-[var(--ink-muted)]">Pricing Coverage</div>
          <div className="text-2xl font-semibold num-tabular mt-1">{formatPct(cov?.pricedShare)}</div>
          <div className="text-xs text-[var(--ink-faint)] mt-0.5">
            {cov ? `${cov.pricedRequests.toLocaleString()} / ${cov.tokenizedRequests.toLocaleString()} requests` : "—"}
          </div>
        </div>
        <div className="panel-surface p-4">
          <div className="text-xs text-[var(--ink-muted)]">Pricing Registry</div>
          <div className="text-xl font-semibold font-mono-tech mt-1">v{data?.pricingRegistry.version || "—"}</div>
          <div className="text-xs text-[var(--ink-faint)] mt-0.5">
            Updated {data?.pricingRegistry.updatedAt || "—"} · {data?.pricingRegistry.customPricesCount || 0} custom
          </div>
        </div>
        <div className="panel-surface p-4">
          <div className="text-xs text-[var(--ink-muted)]">Historical Window</div>
          <div className="text-sm font-mono-tech font-semibold mt-1">
            {cov?.earliestTimestamp ? cov.earliestTimestamp.slice(0, 10) : "—"} → {cov?.latestTimestamp ? cov.latestTimestamp.slice(0, 10) : "—"}
          </div>
          <div className="text-xs text-[var(--ink-faint)] mt-0.5">{cov?.totalEvents.toLocaleString() || 0} observed events</div>
        </div>
        <div className="panel-surface p-4">
          <div className="text-xs text-[var(--ink-muted)]">Last Scan Status</div>
          <div className="text-lg font-semibold mt-1 capitalize">{data?.lastScan?.status || "No scan run"}</div>
          <div className="text-xs text-[var(--ink-faint)] mt-0.5">
            {data?.lastScan ? `${data.lastScan.unsupported_records} unsupported · ${data.lastScan.elapsed_ms}ms` : "Run Rescan to index"}
          </div>
        </div>
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
        <section className="lg:col-span-6 panel-surface p-5">
          <h2 className="text-base font-semibold mb-3 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-[#b45309]" />
            Unrecognized / Unpriced Models
          </h2>
          {!data || data.unknownModels.length === 0 ? (
            <div className="text-sm text-[var(--ink-muted)]">All observed model requests matched verified or custom pricing entries.</div>
          ) : (
            <>
              <p className="text-xs text-[var(--ink-muted)] mb-3">
                These models were kept unpriced (null) rather than silently inheriting another model&apos;s rate. Add custom pricing in{" "}
                <Link href="/costs" className="text-[var(--accent)] underline">Subscriptions &amp; Costs</Link>.
              </p>
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
                    <th className="pb-2 font-medium">Model</th>
                    <th className="pb-2 font-medium text-right">Requests</th>
                    <th className="pb-2 font-medium text-right">Tokens</th>
                  </tr>
                </thead>
                <tbody>
                  {data.unknownModels.map((u) => (
                    <tr key={u.model} className="border-b border-[var(--border)] last:border-0">
                      <td className="py-2 font-mono-tech font-medium">{u.model}</td>
                      <td className="py-2 text-right num-tabular">{u.requests.toLocaleString()}</td>
                      <td className="py-2 text-right num-tabular">{u.tokens.toLocaleString()}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </section>

        <section className="lg:col-span-6 panel-surface p-5">
          <h2 className="text-base font-semibold mb-3 flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-[var(--accent)]" />
            Provenance Categories &amp; Field Coverage
          </h2>
          <div className="space-y-2 mb-4">
            {(data?.provenanceLegend || []).map((p) => (
              <div key={p.category} className="text-xs flex gap-2">
                <span className="pastel-pill pill-sage shrink-0">{p.category}</span>
                <span className="text-[var(--ink-muted)]">{p.description}</span>
              </div>
            ))}
          </div>
          {cov && (
            <div className="pt-3 border-t border-[var(--border)] grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
              {Object.entries(cov.fieldAvailability).map(([k, v]) => (
                <div key={k} className="p-2 rounded bg-[var(--surface-inset)]">
                  <div className="text-[var(--ink-muted)]">{k}</div>
                  <div className="font-mono-tech font-semibold">{v.toLocaleString()} events</div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </ShellFrame>
  );
}

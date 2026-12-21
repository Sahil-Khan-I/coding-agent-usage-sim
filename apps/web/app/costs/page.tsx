"use client";

import { useCallback, useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { formatUsd } from "@agentscope/analytics";
import { apiDelete, apiGet, apiPost } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";

interface CostsResponse {
  pricingVersion: string;
  currency: string;
  expenditure: {
    actualBilledUsd: number | null;
    estimatedApiEquivalentUsd: number | null;
    subscriptionMonthlyUsd: number;
    localInferenceUsd: number;
    simulatedUsd: number;
  };
  quotaStatus: string;
  quotaNote: string;
  subscriptions: Array<{ id: string; provider: string; plan_name: string; monthly_usd: number; notes?: string }>;
  registryModels: Array<{
    id: string;
    provider: string;
    displayName: string;
    tier: string;
    inputPer1M: number;
    outputPer1M: number;
    cacheReadPer1M: number;
    cacheWritePer1M: number;
    source: string;
    effectiveDate: string;
  }>;
}

export default function CostsPage() {
  const { filters } = useGlobalFilters();
  const [data, setData] = useState<CostsResponse | null>(null);
  const [planProvider, setPlanProvider] = useState("anthropic");
  const [planName, setPlanName] = useState("Claude Max");
  const [planUsd, setPlanUsd] = useState("100");

  const load = useCallback(async () => {
    const qs = filters.includeSimulated ? "?includeSimulated=true" : "";
    const res = await apiGet<CostsResponse>(`/api/costs${qs}`);
    setData(res);
  }, [filters.includeSimulated]);

  useEffect(() => {
    load();
  }, [load]);

  const addSubscription = async (e: React.FormEvent) => {
    e.preventDefault();
    const id = `${planProvider}_${planName}`.toLowerCase().replace(/[^a-z0-9]+/g, "_");
    await apiPost("/api/costs/subscriptions", {
      id,
      provider: planProvider,
      planName,
      monthlyUsd: Number(planUsd) || 0,
    });
    load();
  };

  const removeSub = async (id: string) => {
    await apiDelete(`/api/costs/subscriptions/${encodeURIComponent(id)}`);
    load();
  };

  const exp = data?.expenditure;

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Cost Intelligence</h1>
        <p className="text-sm text-[var(--ink-muted)] mt-1">
          Explicitly separates actual billed API expenditure, estimated API-equivalent volume, monthly subscriptions, local inference, and simulated workloads.
        </p>
      </div>

      {/* Five distinct expenditure categories */}
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3 mb-6">
        {[
          {
            label: "1. Actual Billed",
            val: formatUsd(exp?.actualBilledUsd),
            note: "Recorded directly in agent logs",
            pill: "pill-sage",
          },
          {
            label: "2. API-Equivalent",
            val: formatUsd(exp?.estimatedApiEquivalentUsd),
            note: `Versioned list rates (${data?.pricingVersion || "—"})`,
            pill: "pill-sky",
          },
          {
            label: "3. Subscriptions",
            val: exp ? `$${exp.subscriptionMonthlyUsd.toFixed(2)}/mo` : "—",
            note: "User-entered flat plans",
            pill: "pill-lavender",
          },
          {
            label: "4. Local Inference",
            val: exp ? `$${exp.localInferenceUsd.toFixed(2)}` : "—",
            note: "API fee ($0); see Simulator for hardware",
            pill: "pill-sage",
          },
          {
            label: "5. Simulated",
            val: exp ? `$${exp.simulatedUsd.toFixed(2)}` : "—",
            note: "Synthetic demo / policy runs",
            pill: "pill-butter",
          },
        ].map((c) => (
          <div key={c.label} className="panel-surface p-4">
            <span className={`pastel-pill ${c.pill}`}>{c.label}</span>
            <div className="mt-2 text-2xl font-semibold num-tabular">{c.val}</div>
            <div className="mt-1 text-xs text-[var(--ink-faint)]">{c.note}</div>
          </div>
        ))}
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
        <section className="lg:col-span-5 panel-surface p-5">
          <h2 className="text-base font-semibold mb-1">Monthly Subscriptions</h2>
          <p className="text-xs text-[var(--ink-muted)] mb-4">
            Quota status: <strong className="text-[var(--ink)]">{data?.quotaStatus || "unavailable"}</strong> — {data?.quotaNote}
          </p>

          <form onSubmit={addSubscription} className="grid grid-cols-3 gap-2 mb-4">
            <input
              value={planProvider}
              onChange={(e) => setPlanProvider(e.target.value)}
              placeholder="Provider"
              className="px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs"
            />
            <input
              value={planName}
              onChange={(e) => setPlanName(e.target.value)}
              placeholder="Plan name"
              className="px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs"
            />
            <div className="flex gap-1.5">
              <input
                type="number"
                step="1"
                value={planUsd}
                onChange={(e) => setPlanUsd(e.target.value)}
                placeholder="USD"
                className="w-full px-2 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs"
              />
              <button type="submit" className="btn-tactile btn-tactile-primary px-2.5" aria-label="Add subscription">
                <Plus className="w-3.5 h-3.5" />
              </button>
            </div>
          </form>

          <div className="space-y-2">
            {(data?.subscriptions || []).length === 0 ? (
              <div className="text-xs text-[var(--ink-muted)]">No monthly subscriptions added yet.</div>
            ) : (
              data!.subscriptions.map((s) => (
                <div key={s.id} className="flex items-center justify-between p-2.5 rounded-lg bg-[var(--surface-inset)] text-xs">
                  <div>
                    <div className="font-semibold">{s.plan_name}</div>
                    <div className="text-[var(--ink-muted)] capitalize">{s.provider}</div>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="font-mono-tech font-semibold">${s.monthly_usd.toFixed(2)}/mo</span>
                    <button type="button" onClick={() => removeSub(s.id)} className="text-[var(--ink-faint)] hover:text-[var(--danger)] cursor-pointer">
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>

        <section className="lg:col-span-7 panel-surface p-5 overflow-hidden">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-base font-semibold">Versioned Pricing Registry ({data?.pricingVersion || "—"})</h2>
            <span className="text-xs text-[var(--ink-muted)]">USD per 1M tokens</span>
          </div>
          <div className="overflow-x-auto max-h-80 overflow-y-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
                  <th className="pb-2 pr-3 font-medium">Model</th>
                  <th className="pb-2 px-2.5 font-medium text-right">In</th>
                  <th className="pb-2 px-2.5 font-medium text-right">Out</th>
                  <th className="pb-2 px-2.5 font-medium text-right whitespace-nowrap">Cache R</th>
                  <th className="pb-2 pl-3 font-medium">Source &amp; Effective</th>
                </tr>
              </thead>
              <tbody>
                {(data?.registryModels || []).map((m) => (
                  <tr key={m.id} className="border-b border-[var(--border)] last:border-0">
                    <td className="py-2 pr-3 font-mono-tech font-medium whitespace-nowrap">{m.id}</td>
                    <td className="py-2 px-2.5 text-right num-tabular">${m.inputPer1M.toFixed(2)}</td>
                    <td className="py-2 px-2.5 text-right num-tabular">${m.outputPer1M.toFixed(2)}</td>
                    <td className="py-2 px-2.5 text-right num-tabular">${m.cacheReadPer1M.toFixed(3)}</td>
                    <td className="py-2 pl-3 text-[var(--ink-muted)]">
                      {m.source} · {m.effectiveDate}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </ShellFrame>
  );
}

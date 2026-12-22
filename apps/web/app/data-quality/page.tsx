"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ShieldCheck, AlertTriangle, RefreshCw, Database } from "lucide-react";
import { formatPct } from "@agentscope/analytics";
import { apiGet, apiPost } from "@/lib/api";
import { ShellFrame } from "@/components/ShellFrame";

interface ReconciliationAgent {
  agentId: string;
  name: string;
  installed: boolean;
  sourceFilesDiscovered: number;
  sourceSessionsDiscovered: number;
  sourceSessionsUsable: number;
  sessionsImported: number;
  sessionsFull: number;
  sessionsPartial: number;
  discrepancyCount: number;
  earliestAvailableSession: string | null;
  latestAvailableSession: string | null;
  modelRequests: number;
  requestsWithTokens: number;
  requestsWithModel: number;
  requestsPriced: number;
  reasons: string[];
}

interface AuditedModel {
  agentId: string;
  rawModel: string | null;
  normalizedModel: string | null;
  provider: string;
  requests: number;
  pricedRequests: number;
  unpricedRequests: number;
  inputTokens: number;
  outputTokens: number;
  cacheReadTokens: number;
  cacheWriteTokens: number;
  totalTokens: number;
  matchedPricingId: string | null;
  pricingStatus: string;
  failureReason: string | null;
  lastSeen: string | null;
}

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
  reconciliation?: { agents: ReconciliationAgent[] };
  pricingAudit?: {
    pricingVersion: string;
    summary: {
      totalTokenizedRequests: number;
      pricedRequests: number;
      unpricedRequests: number;
      requestCoveragePct: number;
      totalInputOutputTokens: number;
      pricedInputOutputTokens: number;
      tokenWeightedIoCoveragePct: number;
    };
    models: AuditedModel[];
  };
  integrity?: {
    healthy: boolean;
    duplicateSourceRecords: number;
    orphanEvents: number;
    eventsEstimatedUsd: number;
    rollupsEstimatedUsd: number;
    sessionsEstimatedUsd: number;
  };
}

export default function DataQualityPage() {
  const [data, setData] = useState<DataQualityResponse | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [banner, setBanner] = useState<string | null>(null);
  const [aliasDrafts, setAliasDrafts] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    const res = await apiGet<DataQualityResponse>("/api/data-quality");
    setData(res);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleBackfill = async () => {
    setBusy("backfill");
    setBanner(null);
    try {
      const res = await apiPost<{ status: string; discovered: number; inserted: number; updated: number; sessionsTouched: number }>(
        "/api/backfill",
        { reprice: true }
      );
      setBanner(
        `Historical backfill ${res.status}: ${res.discovered.toLocaleString()} discovered, ${res.inserted.toLocaleString()} inserted, ${res.updated.toLocaleString()} repriced (${res.sessionsTouched} sessions touched).`
      );
      await load();
    } finally {
      setBusy(null);
    }
  };

  const handleReprice = async () => {
    setBusy("reprice");
    setBanner(null);
    try {
      const res = await apiPost<{ repriced: number; unpriced: number; beforeEstimatedUsd: number; afterEstimatedUsd: number }>(
        "/api/pricing/reprice",
        {}
      );
      setBanner(
        `Repriced ${res.repriced.toLocaleString()} requests (${res.unpriced.toLocaleString()} unpriced remaining). Estimated API total: $${res.beforeEstimatedUsd.toFixed(2)} → $${res.afterEstimatedUsd.toFixed(2)}.`
      );
      await load();
    } finally {
      setBusy(null);
    }
  };

  const handleOverride = async (rawModel: string) => {
    const target = (aliasDrafts[rawModel] || "").trim();
    if (!target) return;
    setBusy(`override:${rawModel}`);
    try {
      await apiPost("/api/pricing/overrides", { rawModel, targetModelId: target, reprice: true });
      setBanner(`Mapped '${rawModel}' → '${target}' and repriced affected sessions.`);
      await load();
    } finally {
      setBusy(null);
    }
  };

  const cov = data?.coverage;
  const paSum = data?.pricingAudit?.summary;
  const recAgents = data?.reconciliation?.agents || [];
  const auditedModels = data?.pricingAudit?.models || [];

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Coverage, Reconciliation &amp; Diagnostics</h1>
          <p className="text-sm text-[var(--ink-muted)] mt-1">
            Independent source-vs-database reconciliation, token-weighted pricing coverage, and unresolved model resolution. Missing data never becomes zero.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={handleBackfill}
            disabled={busy !== null}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium bg-[var(--accent)] text-white hover:opacity-90 disabled:opacity-50"
          >
            <Database className="w-3.5 h-3.5" />
            {busy === "backfill" ? "Backfilling..." : "Run Historical Backfill"}
          </button>
          <button
            onClick={handleReprice}
            disabled={busy !== null}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium border border-[var(--border)] bg-[var(--surface)] hover:bg-[var(--surface-inset)] disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${busy === "reprice" ? "animate-spin" : ""}`} />
            {busy === "reprice" ? "Repricing..." : "Reprice All"}
          </button>
        </div>
      </div>

      {banner && (
        <div className="mb-5 p-3 rounded-md border border-[var(--border)] bg-[var(--surface-inset)] text-xs font-medium">
          {banner}
        </div>
      )}

      {/* Coverage Strip */}
      <section className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-6">
        <div className="panel-surface p-4">
          <div className="text-xs text-[var(--ink-muted)]">Request-Level Pricing</div>
          <div className="text-2xl font-semibold num-tabular mt-1">
            {paSum ? `${paSum.requestCoveragePct.toFixed(1)}%` : formatPct(cov?.pricedShare)}
          </div>
          <div className="text-xs text-[var(--ink-faint)] mt-0.5">
            {paSum
              ? `${paSum.pricedRequests.toLocaleString()} / ${paSum.totalTokenizedRequests.toLocaleString()} requests`
              : cov
              ? `${cov.pricedRequests.toLocaleString()} / ${cov.tokenizedRequests.toLocaleString()} requests`
              : "—"}
          </div>
        </div>
        <div className="panel-surface p-4">
          <div className="text-xs text-[var(--ink-muted)]">Token-Weighted I/O Coverage</div>
          <div className="text-2xl font-semibold num-tabular mt-1">
            {paSum ? `${paSum.tokenWeightedIoCoveragePct.toFixed(1)}%` : "—"}
          </div>
          <div className="text-xs text-[var(--ink-faint)] mt-0.5">
            {paSum ? `${paSum.pricedInputOutputTokens.toLocaleString()} / ${paSum.totalInputOutputTokens.toLocaleString()} I/O tokens` : "—"}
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
          <div className="text-xs text-[var(--ink-muted)]">DB &amp; Rollup Integrity</div>
          <div className="text-lg font-semibold mt-1">
            {data?.integrity ? (data.integrity.healthy ? "Healthy (0 drift)" : "Needs Reprice") : "—"}
          </div>
          <div className="text-xs text-[var(--ink-faint)] mt-0.5">
            Registry v{data?.pricingRegistry.version || "—"} · {data?.pricingRegistry.modelsCount || 0} models
          </div>
        </div>
      </section>

      {/* Historical Session Reconciliation */}
      <section className="panel-surface p-5 mb-6 overflow-x-auto">
        <h2 className="text-base font-semibold mb-3">Historical Session Reconciliation (Source vs Database)</h2>
        <table className="w-full text-xs">
          <thead>
            <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
              <th className="pb-2 font-medium">Agent</th>
              <th className="pb-2 font-medium text-right">Files</th>
              <th className="pb-2 font-medium text-right">Source Sessions</th>
              <th className="pb-2 font-medium text-right">Imported</th>
              <th className="pb-2 font-medium text-right">Diff</th>
              <th className="pb-2 font-medium text-right">Tokenized Reqs</th>
              <th className="pb-2 font-medium text-right">Priced Reqs</th>
              <th className="pb-2 font-medium">Date Range</th>
              <th className="pb-2 font-medium">Notes / Limitations</th>
            </tr>
          </thead>
          <tbody>
            {recAgents.map((a) => (
              <tr key={a.agentId} className="border-b border-[var(--border)] last:border-0 align-top">
                <td className="py-2.5 font-medium">
                  <Link href={`/sessions?agent=${a.agentId}&range=all`} className="text-[var(--accent)] hover:underline">
                    {a.name}
                  </Link>
                </td>
                <td className="py-2.5 text-right num-tabular">{a.sourceFilesDiscovered.toLocaleString()}</td>
                <td className="py-2.5 text-right num-tabular">{a.sourceSessionsDiscovered.toLocaleString()}</td>
                <td className="py-2.5 text-right num-tabular">{a.sessionsImported.toLocaleString()}</td>
                <td className={`py-2.5 text-right num-tabular font-semibold ${a.discrepancyCount > 0 ? "text-[#b45309]" : ""}`}>
                  {a.discrepancyCount}
                </td>
                <td className="py-2.5 text-right num-tabular">{a.requestsWithTokens.toLocaleString()}</td>
                <td className="py-2.5 text-right num-tabular">{a.requestsPriced.toLocaleString()}</td>
                <td className="py-2.5 font-mono-tech whitespace-nowrap">
                  {(a.earliestAvailableSession || "—").slice(0, 10)} → {(a.latestAvailableSession || "—").slice(0, 10)}
                </td>
                <td className="py-2.5 text-[var(--ink-muted)] max-w-xs">{a.reasons.join(" ") || "Complete"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {/* Model Pricing Audit & Unresolved Resolution */}
      <section className="panel-surface p-5 mb-6 overflow-x-auto">
        <h2 className="text-base font-semibold mb-3 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-[var(--accent)]" />
          Observed Model Pricing Audit (Sorted by Token Volume)
        </h2>
        {auditedModels.length === 0 ? (
          <div className="text-sm text-[var(--ink-muted)]">No tokenized model requests recorded yet.</div>
        ) : (
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)]">
                <th className="pb-2 font-medium">Agent</th>
                <th className="pb-2 font-medium">Model</th>
                <th className="pb-2 font-medium">Provider</th>
                <th className="pb-2 font-medium text-right">Requests</th>
                <th className="pb-2 font-medium text-right">Input</th>
                <th className="pb-2 font-medium text-right">Output</th>
                <th className="pb-2 font-medium text-right">Cache Read</th>
                <th className="pb-2 font-medium">Matched ID</th>
                <th className="pb-2 font-medium">Status</th>
                <th className="pb-2 font-medium">Action</th>
              </tr>
            </thead>
            <tbody>
              {auditedModels.map((m, idx) => (
                <tr key={`${m.agentId}:${m.rawModel}:${idx}`} className="border-b border-[var(--border)] last:border-0">
                  <td className="py-2 font-medium">{m.agentId}</td>
                  <td className="py-2 font-mono-tech">{m.rawModel || "unknown"}</td>
                  <td className="py-2">{m.provider}</td>
                  <td className="py-2 text-right num-tabular">{m.requests.toLocaleString()}</td>
                  <td className="py-2 text-right num-tabular">{m.inputTokens.toLocaleString()}</td>
                  <td className="py-2 text-right num-tabular">{m.outputTokens.toLocaleString()}</td>
                  <td className="py-2 text-right num-tabular">{m.cacheReadTokens.toLocaleString()}</td>
                  <td className="py-2 font-mono-tech">{m.matchedPricingId || "—"}</td>
                  <td className="py-2">
                    <span className={`pastel-pill ${m.unpricedRequests > 0 ? "pill-amber" : "pill-sage"}`}>
                      {m.pricingStatus}
                    </span>
                  </td>
                  <td className="py-2">
                    {m.unpricedRequests > 0 && m.rawModel ? (
                      <div className="flex items-center gap-1">
                        <input
                          type="text"
                          placeholder="target model id"
                          value={aliasDrafts[m.rawModel] || ""}
                          onChange={(e) => setAliasDrafts((prev) => ({ ...prev, [m.rawModel!]: e.target.value }))}
                          className="px-2 py-0.5 text-xs border border-[var(--border)] rounded bg-[var(--surface)] w-32"
                        />
                        <button
                          onClick={() => handleOverride(m.rawModel!)}
                          disabled={busy !== null}
                          className="px-2 py-0.5 text-xs rounded bg-[var(--accent)] text-white"
                        >
                          Map
                        </button>
                      </div>
                    ) : (
                      <span className="text-[var(--ink-faint)]">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 mb-6">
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

        <section className="lg:col-span-6 panel-surface p-5">
          <h2 className="text-base font-semibold mb-3">Pricing Confidence Breakdown</h2>
          <div className="space-y-2">
            {(data?.confidenceBreakdown || []).map((c) => (
              <div key={c.confidence} className="flex items-center justify-between text-xs p-2 rounded bg-[var(--surface-inset)]">
                <span className="font-mono-tech">{c.confidence}</span>
                <span className="num-tabular font-semibold">{c.requests.toLocaleString()} requests</span>
              </div>
            ))}
          </div>
          <p className="text-xs text-[var(--ink-muted)] mt-4">
            Custom model rates can also be configured in{" "}
            <Link href="/costs" className="text-[var(--accent)] underline">Subscriptions &amp; Costs</Link>.
          </p>
        </section>
      </div>
    </ShellFrame>
  );
}

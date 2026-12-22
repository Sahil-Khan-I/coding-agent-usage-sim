"use client";

import { useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronUp, Database, RefreshCw } from "lucide-react";
import { formatPct } from "@agentscope/analytics";
import { apiGet } from "@/lib/api";
import { ShellFrame } from "@/components/ShellFrame";

interface DataSourceItem {
  agentId: string;
  name: string;
  version: string;
  state: string;
  enabled: boolean;
  detected: boolean;
  rootPath: string | null;
  lastScannedAt: string | null;
  sessions: number;
  events: number;
  firstDay: string | null;
  lastDay: string | null;
  hasTokenFields: boolean;
  hasModelIds: boolean;
  tokenizedRequests: number;
  pricedRequests: number;
  pricingCoverage: number | null;
  setupGuide: string;
}

interface ScanHistoryItem {
  runId: string;
  status: string;
  mode: string;
  agentsDiscovered: number;
  filesExamined: number;
  filesRead: number;
  sessionsTouched: number;
  eventsProcessed: number;
  eventsInserted: number;
  duplicatesSkipped: number;
  unsupportedRecords: number;
  elapsedMs: number;
  diagnostics: string[];
  startedAt: string | null;
  finishedAt: string | null;
}

const STATE_BADGES: Record<string, { label: string; cls: string }> = {
  detected_collecting: { label: "Collecting tokens", cls: "pill-mint" },
  detected_metadata_only: { label: "Metadata only", cls: "pill-sky" },
  detected_empty: { label: "Detected · no records", cls: "pill-butter" },
  disabled: { label: "Disabled", cls: "pill-peach" },
  experimental: { label: "Experimental", cls: "pill-lavender" },
  not_installed: { label: "Not installed", cls: "pill-sage" },
};

export default function DataSourcesPage() {
  const [data, setData] = useState<{
    sources: DataSourceItem[];
    summary: { totalAdapters: number; installed: number; collectingTokens: number; metadataOnly: number; needsData: number };
    scanHistory: ScanHistoryItem[];
  } | null>(null);
  const [expandedRun, setExpandedRun] = useState<string | null>(null);
  const [scanningMode, setScanningMode] = useState<"incremental" | "full" | null>(null);

  const load = useCallback(async () => {
    const res = await apiGet<typeof data>("/api/data-sources");
    setData(res);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const runScan = (mode: "incremental" | "full") => {
    if (scanningMode) return;
    setScanningMode(mode);
    const es = new EventSource(`/api/scan/stream?mode=${mode}`);
    es.onmessage = (ev) => {
      try {
        const d = JSON.parse(ev.data) as { status: string };
        if (d.status === "completed" || d.status === "failed") {
          es.close();
          setScanningMode(null);
          load();
        }
      } catch {
        es.close();
        setScanningMode(null);
      }
    };
    es.onerror = () => {
      es.close();
      setScanningMode(null);
    };
  };

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="flex flex-wrap items-end justify-between gap-3 mb-6">
        <div>
          <h1 className="font-editorial text-3xl font-semibold">Data Sources &amp; Scan Transparency</h1>
          <p className="text-xs text-[var(--ink-muted)] mt-1">
            Read-only discovery across 26 adapters. Installation detection is kept strictly separate from verified token collection.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => runScan("incremental")} disabled={Boolean(scanningMode)} className="btn-tactile btn-tactile-primary">
            <RefreshCw className={`w-3.5 h-3.5 ${scanningMode === "incremental" ? "animate-spin" : ""}`} />
            {scanningMode === "incremental" ? "Scanning..." : "Incremental Scan"}
          </button>
          <button type="button" onClick={() => runScan("full")} disabled={Boolean(scanningMode)} className="btn-tactile">
            <Database className="w-3.5 h-3.5" />
            {scanningMode === "full" ? "Re-indexing..." : "Safe Full Re-index"}
          </button>
        </div>
      </div>

      {data && (
        <section className="grid grid-cols-2 sm:grid-cols-5 border border-[var(--border)] bg-[var(--surface)] rounded-xl overflow-hidden mb-6">
          {[
            ["Adapters", data.summary.totalAdapters],
            ["Installed", data.summary.installed],
            ["Collecting Tokens", data.summary.collectingTokens],
            ["Metadata Only", data.summary.metadataOnly],
            ["Empty / Needs Data", data.summary.needsData],
          ].map(([k, v], i) => (
            <div key={String(k)} className={`p-3.5 ${i > 0 ? "border-t sm:border-t-0 sm:border-l border-[var(--border)]" : ""}`}>
              <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--ink-faint)]">{String(k)}</div>
              <div className="text-2xl font-semibold num-tabular mt-0.5">{Number(v).toLocaleString()}</div>
            </div>
          ))}
        </section>
      )}

      <section className="panel-surface overflow-x-auto mb-6">
        <div className="px-4 py-3 border-b border-[var(--border)] font-semibold text-sm">Recent Scan Runs &amp; Diagnostics</div>
        <div className="divide-y divide-[var(--border)]">
          {(data?.scanHistory || []).map((run) => {
            const open = expandedRun === run.runId;
            return (
              <div key={run.runId} className="px-4 py-3 text-xs">
                <button
                  type="button"
                  onClick={() => setExpandedRun(open ? null : run.runId)}
                  className="w-full flex flex-wrap items-center justify-between gap-2 text-left cursor-pointer"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={`pastel-pill ${run.mode === "full" ? "pill-lavender" : "pill-sky"}`}>{run.mode}</span>
                    <span className="font-mono-tech font-medium">{run.runId}</span>
                    <span className="text-[var(--ink-muted)]">{(run.finishedAt || run.startedAt || "").replace("T", " ").slice(0, 19)}</span>
                  </div>
                  <div className="flex items-center gap-3 font-mono-tech text-[11px] text-[var(--ink-muted)]">
                    <span>{run.eventsProcessed.toLocaleString()} parsed</span>
                    <span>{run.eventsInserted.toLocaleString()} inserted</span>
                    <span>{run.duplicatesSkipped.toLocaleString()} dup skipped</span>
                    <span>{run.sessionsTouched} sess touched</span>
                    <span>{run.elapsedMs}ms</span>
                    {open ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
                  </div>
                </button>
                {open && (
                  <pre className="mt-2.5 p-3 rounded-lg bg-[var(--surface-inset)] border border-[var(--border)] font-mono-tech text-[11px] whitespace-pre-wrap">
                    {run.diagnostics.length > 0
                      ? run.diagnostics.join("\n")
                      : `agents=${run.agentsDiscovered}, files_examined=${run.filesExamined}, unsupported=${run.unsupportedRecords}`}
                  </pre>
                )}
              </div>
            );
          })}
        </div>
      </section>

      <section className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {(data?.sources || []).map((src) => {
          const badge = STATE_BADGES[src.state] || STATE_BADGES.not_installed;
          return (
            <article key={src.agentId} className="panel-surface p-4 flex flex-col">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold">{src.name}</h2>
                  <div className="text-[11px] font-mono-tech text-[var(--ink-faint)]">{src.agentId} · v{src.version}</div>
                </div>
                <span className={`pastel-pill ${badge.cls}`}>{badge.label}</span>
              </div>

              <div className="grid grid-cols-3 gap-2 my-3 text-xs">
                <div className="panel-subtle p-2">
                  <div className="text-[10px] text-[var(--ink-faint)] uppercase">Sessions</div>
                  <div className="font-semibold num-tabular">{src.sessions.toLocaleString()}</div>
                </div>
                <div className="panel-subtle p-2">
                  <div className="text-[10px] text-[var(--ink-faint)] uppercase">Events</div>
                  <div className="font-semibold num-tabular">{src.events.toLocaleString()}</div>
                </div>
                <div className="panel-subtle p-2">
                  <div className="text-[10px] text-[var(--ink-faint)] uppercase">Priced</div>
                  <div className="font-semibold num-tabular">{src.pricingCoverage == null ? "—" : formatPct(src.pricingCoverage)}</div>
                </div>
              </div>

              <div className="text-[11px] text-[var(--ink-muted)] space-y-1">
                <div>Tokens: {src.hasTokenFields ? "Available" : "Unavailable"} · Models: {src.hasModelIds ? "Available" : "Unavailable"}</div>
                {src.firstDay && src.lastDay && <div>Coverage: {src.firstDay} → {src.lastDay}</div>}
              </div>

              <p className="mt-auto pt-3 text-[11px] text-[var(--ink-faint)] leading-relaxed">{src.setupGuide}</p>
            </article>
          );
        })}
      </section>
    </ShellFrame>
  );
}

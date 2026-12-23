"use client";

import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Download, ShieldCheck } from "lucide-react";
import { formatPct, formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";

interface WrappedData {
  totalTokens: number;
  summaryOnlyTokens: number;
  summaryOnlySessions: number;
  inputTokens: number | null;
  outputTokens: number | null;
  cacheReadTokens: number | null;
  cacheHitShare: number | null;
  sessions: number;
  activeDays: number;
  longestStreak: number;
  estimatedUsd: number | null;
  topAgent: { agentId: string; sessions: number; modelRequests: number } | null;
  topModel: { model: string; provider: string | null; requests: number; inputTokens: number; cacheReadTokens: number; outputTokens: number } | null;
  busiestDay: { day: string; tokens: number; requests: number } | null;
  topProject: { name: string; requests: number; tokens: number } | null;
  largestSession: { sessionId: string; agentId: string; primaryModel: string | null; modelRequests: number } | null;
  privacyNote: string;
}

export default function WrappedPage() {
  const { filters } = useGlobalFilters();
  const [data, setData] = useState<WrappedData | null>(null);
  const [idx, setIdx] = useState(0);
  const [anon, setAnon] = useState(true);

  useEffect(() => {
    const qs = filters.includeSimulated ? "?includeSimulated=true" : "";
    apiGet<WrappedData>(`/api/wrapped${qs}`).then(setData).catch(() => {});
  }, [filters.includeSimulated]);

  const slides = data
    ? [
        { k: "TOTAL CONSUMPTION", big: formatTokens(data.totalTokens), sub: `${formatTokens(data.inputTokens)} uncached · ${formatTokens(data.cacheReadTokens)} cached · ${formatTokens(data.outputTokens)} output${data.summaryOnlyTokens > 0 ? ` · ${formatTokens(data.summaryOnlyTokens)} session summary-only across ${data.summaryOnlySessions.toLocaleString()} sessions` : ""}`, bg: "var(--sage)", fg: "var(--sage-ink)" },
        { k: "MOST-USED CODING AGENT", big: data.topAgent?.agentId || "Unavailable", sub: data.topAgent ? `${data.topAgent.sessions.toLocaleString()} sessions · ${data.topAgent.modelRequests.toLocaleString()} requests` : "No sessions found", bg: "var(--mint)", fg: "var(--mint-ink)" },
        { k: "TOP MODEL BY VOLUME", big: data.topModel?.model || "Unavailable", sub: data.topModel ? `${data.topModel.provider || "unknown"} · ${data.topModel.requests.toLocaleString()} requests` : "No model data", bg: "var(--lavender)", fg: "var(--lavender-ink)" },
        { k: "CACHE UTILIZATION", big: formatPct(data.cacheHitShare), sub: `${formatTokens(data.cacheReadTokens)} tokens served from cache`, bg: "var(--sky)", fg: "var(--sky-ink)" },
        { k: "BUSIEST DAY", big: data.busiestDay?.day || "—", sub: data.busiestDay ? `${formatTokens(data.busiestDay.tokens)} tokens · ${data.busiestDay.requests.toLocaleString()} requests` : "No activity", bg: "var(--butter)", fg: "var(--butter-ink)" },
        { k: "API-EQUIVALENT VALUE", big: data.estimatedUsd == null || data.estimatedUsd === 0 ? "Unpriced" : formatUsd(data.estimatedUsd), sub: "Public list rates only — never merged with flat subscriptions", bg: "var(--peach)", fg: "var(--peach-ink)" },
        { k: "CONSISTENCY & STREAK", big: `${data.longestStreak} days`, sub: `${data.activeDays} active days across ${data.sessions.toLocaleString()} sessions`, bg: "var(--sage)", fg: "var(--sage-ink)" },
      ]
    : [];

  const cur = slides[idx] || slides[0];

  const downloadSvg = () => {
    if (!cur) return;
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">
  <rect width="1200" height="630" rx="28" fill="#f6f5ef"/>
  <rect x="48" y="48" width="1104" height="534" rx="22" fill="#fffdf8" stroke="#dadfd3" stroke-width="2"/>
  <text x="96" y="130" font-family="ui-monospace, monospace" font-size="22" font-weight="600" fill="#596157">${cur.k}</text>
  <text x="96" y="330" font-family="Georgia, serif" font-size="96" font-weight="700" fill="#222820">${cur.big.replace(/&/g, "&amp;")}</text>
  <text x="96" y="410" font-family="-apple-system, sans-serif" font-size="28" fill="#596157">${cur.sub.replace(/&/g, "&amp;")}</text>
  <text x="96" y="530" font-family="ui-monospace, monospace" font-size="18" fill="#7b8378">AgentScope Local Observatory${anon ? " · Anonymous Recap" : ""}</text>
</svg>`;
    const blob = new Blob([svg], { type: "image/svg+xml" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `agentscope-wrapped-${idx + 1}.svg`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <ShellFrame>
      <div className="flex flex-wrap items-end justify-between gap-3 mb-6">
        <div>
          <span className="pastel-pill pill-mint mb-2">
            <ShieldCheck className="w-3.5 h-3.5" />
            Real local telemetry · Anonymous by default
          </span>
          <h1 className="font-editorial text-3xl font-semibold">AI Wrapped</h1>
        </div>
        <div className="flex items-center gap-2">
          <label className="inline-flex items-center gap-1.5 text-xs text-[var(--ink-muted)] cursor-pointer mr-2">
            <input type="checkbox" checked={anon} onChange={(e) => setAnon(e.target.checked)} className="accent-[var(--accent)]" />
            Hide project names
          </label>
          <button type="button" onClick={downloadSvg} disabled={!cur} className="btn-tactile btn-tactile-primary">
            <Download className="w-3.5 h-3.5" />
            Export Slide SVG (1200×630)
          </button>
        </div>
      </div>

      {cur ? (
        <section className="max-w-3xl mx-auto">
          <div
            className="rounded-2xl border border-[var(--border-strong)] p-8 sm:p-14 min-h-[340px] flex flex-col justify-between transition-colors"
            style={{ background: cur.bg, color: cur.fg }}
          >
            <div className="font-mono-tech text-xs font-semibold tracking-widest opacity-80">{cur.k}</div>
            <div className="my-8">
              <div className="font-editorial text-5xl sm:text-7xl font-bold tracking-tight break-words">{cur.big}</div>
              <p className="text-base sm:text-lg mt-3 opacity-85">{cur.sub}</p>
            </div>
            <div className="flex items-center justify-between text-xs font-mono-tech opacity-75">
              <span>AgentScope Local Observatory</span>
              <span>{idx + 1} / {slides.length}</span>
            </div>
          </div>

          <div className="flex items-center justify-between mt-5">
            <button type="button" onClick={() => setIdx((i) => Math.max(0, i - 1))} disabled={idx === 0} className="btn-tactile">
              <ChevronLeft className="w-4 h-4" />
              Previous
            </button>
            <div className="flex gap-1.5">
              {slides.map((_, i) => (
                <button
                  key={i}
                  type="button"
                  onClick={() => setIdx(i)}
                  aria-label={`Slide ${i + 1}`}
                  className={`h-2 rounded-full transition-all cursor-pointer ${i === idx ? "w-6 bg-[var(--accent)]" : "w-2 bg-[var(--border-strong)]"}`}
                />
              ))}
            </div>
            <button type="button" onClick={() => setIdx((i) => Math.min(slides.length - 1, i + 1))} disabled={idx >= slides.length - 1} className="btn-tactile">
              Next
              <ChevronRight className="w-4 h-4" />
            </button>
          </div>
        </section>
      ) : (
        <div className="panel-surface p-10 text-center text-sm text-[var(--ink-muted)]">Loading recap telemetry...</div>
      )}
    </ShellFrame>
  );
}

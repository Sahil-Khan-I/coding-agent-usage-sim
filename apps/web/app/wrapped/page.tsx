"use client";

import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Image as ImageIcon, ShieldCheck } from "lucide-react";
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

const CARD_THEMES = {
  graphite: { label: "Graphite Lime", bg: "#111311", card: "#181b17", border: "#2a2f28", accent: "#a3e635", fg: "#f3f1e8", muted: "#b4b6ad" },
  ivory: { label: "Ivory Sage", bg: "#f6f5ef", card: "#fffdf8", border: "#dadfd3", accent: "#1d5736", fg: "#222820", muted: "#596157" },
  amber: { label: "Amber Night", bg: "#14110d", card: "#1f1a14", border: "#3d3122", accent: "#f59e0b", fg: "#faf5eb", muted: "#b9ab94" },
  nord: { label: "Nord Frost", bg: "#2e3440", card: "#3b4252", border: "#4c566a", accent: "#88c0d0", fg: "#eceff4", muted: "#d8dee9" },
} as const;

type CardThemeKey = keyof typeof CARD_THEMES;

export default function WrappedPage() {
  const { filters } = useGlobalFilters();
  const [data, setData] = useState<WrappedData | null>(null);
  const [period, setPeriod] = useState<"all" | "month" | "year">("all");
  const [cardTheme, setCardTheme] = useState<CardThemeKey>("graphite");
  const [displayName, setDisplayName] = useState("");
  const [idx, setIdx] = useState(0);
  const [anon, setAnon] = useState(true);

  useEffect(() => {
    const now = new Date();
    const params = new URLSearchParams();
    if (filters.includeSimulated) params.set("includeSimulated", "true");
    if (period === "month") {
      params.set("dateFrom", new Date(now.getFullYear(), now.getMonth(), 1).toISOString().slice(0, 10));
    } else if (period === "year") {
      params.set("dateFrom", `${now.getFullYear()}-01-01`);
    }
    const qs = params.toString() ? `?${params.toString()}` : "";
    apiGet<WrappedData>(`/api/wrapped${qs}`).then(setData).catch(() => {});
  }, [filters.includeSimulated, period]);

  const slides = useMemo(() => {
    if (!data) return [];
    const periodLabel = period === "all" ? "ALL TIME" : period === "month" ? "THIS MONTH" : "THIS YEAR";
    return [
      {
        k: `TOTAL CONSUMPTION · ${periodLabel}`,
        big: formatTokens(data.totalTokens),
        sub: `${formatTokens(data.inputTokens)} uncached · ${formatTokens(data.cacheReadTokens)} cached · ${formatTokens(data.outputTokens)} output${data.summaryOnlyTokens > 0 ? ` · ${formatTokens(data.summaryOnlyTokens)} summary-only` : ""}`,
      },
      {
        k: `MOST-USED AGENT · ${periodLabel}`,
        big: data.topAgent?.agentId || "Unavailable",
        sub: data.topAgent ? `${data.topAgent.sessions.toLocaleString()} sessions · ${data.topAgent.modelRequests.toLocaleString()} requests` : "No sessions found",
      },
      {
        k: `FAVORITE MODEL · ${periodLabel}`,
        big: data.topModel?.model || "Unavailable",
        sub: data.topModel ? `${data.topModel.provider || "unknown"} · ${data.topModel.requests.toLocaleString()} requests` : "No model data",
      },
      {
        k: `CACHE UTILIZATION · ${periodLabel}`,
        big: formatPct(data.cacheHitShare),
        sub: `${formatTokens(data.cacheReadTokens)} tokens served from cache`,
      },
      {
        k: `BUSIEST DAY · ${periodLabel}`,
        big: data.busiestDay?.day || "—",
        sub: data.busiestDay ? `${formatTokens(data.busiestDay.tokens)} tokens · ${data.busiestDay.requests.toLocaleString()} requests` : "No activity",
      },
      {
        k: `API-EQUIVALENT VALUE · ${periodLabel}`,
        big: data.estimatedUsd == null || data.estimatedUsd === 0 ? "Unpriced" : formatUsd(data.estimatedUsd),
        sub: "Public list rates only — never merged with flat subscriptions",
      },
      {
        k: `CONSISTENCY & STREAK · ${periodLabel}`,
        big: `${data.longestStreak} days`,
        sub: `${data.activeDays} active days across ${data.sessions.toLocaleString()} sessions`,
      },
    ];
  }, [data, period]);

  const cur = slides[idx] || slides[0];
  const palette = CARD_THEMES[cardTheme];
  const attribution = `${displayName.trim() ? `${displayName.trim()} · ` : ""}Measured locally with AgentScope${anon ? " · Anonymous" : ""}`;

  const renderSvgString = () => {
    if (!cur) return "";
    const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    return `<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">
  <rect width="1200" height="630" fill="${palette.bg}"/>
  <rect x="44" y="44" width="1112" height="542" rx="24" fill="${palette.card}" stroke="${palette.border}" stroke-width="2"/>
  <circle cx="1090" cy="110" r="24" stroke="${palette.accent}" stroke-width="4" fill="none"/>
  <circle cx="1090" cy="110" r="6" fill="${palette.accent}"/>
  <text x="96" y="128" font-family="ui-monospace, monospace" font-size="22" font-weight="600" fill="${palette.accent}">${esc(cur.k)}</text>
  <text x="96" y="325" font-family="Georgia, serif" font-size="92" font-weight="700" fill="${palette.fg}">${esc(cur.big)}</text>
  <text x="96" y="405" font-family="-apple-system, BlinkMacSystemFont, sans-serif" font-size="26" fill="${palette.muted}">${esc(cur.sub)}</text>
  <text x="96" y="532" font-family="ui-monospace, monospace" font-size="18" fill="${palette.muted}">${esc(attribution)}</text>
</svg>`;
  };

  const downloadSvg = () => {
    const svg = renderSvgString();
    if (!svg) return;
    const blob = new Blob([svg], { type: "image/svg+xml" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `agentscope-wrapped-${period}-${idx + 1}.svg`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const downloadPng = () => {
    const svg = renderSvgString();
    if (!svg) return;
    const img = new window.Image();
    const svgBlob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(svgBlob);
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = 1200;
      canvas.height = 630;
      const ctx = canvas.getContext("2d");
      if (ctx) {
        ctx.drawImage(img, 0, 0);
        canvas.toBlob((pngBlob) => {
          if (!pngBlob) return;
          const pngUrl = URL.createObjectURL(pngBlob);
          const a = document.createElement("a");
          a.href = pngUrl;
          a.download = `agentscope-wrapped-${period}-${idx + 1}.png`;
          a.click();
          URL.revokeObjectURL(pngUrl);
        }, "image/png");
      }
      URL.revokeObjectURL(url);
    };
    img.src = url;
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
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex p-0.5 rounded-lg border border-[var(--border)] bg-[var(--surface-inset)] text-xs">
            {(["all", "month", "year"] as const).map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => setPeriod(p)}
                className={`px-2.5 py-1 rounded capitalize cursor-pointer ${
                  period === p ? "bg-[var(--surface)] font-semibold shadow-sm" : "text-[var(--ink-muted)]"
                }`}
              >
                {p === "all" ? "All Time" : p === "month" ? "Monthly" : "Annual"}
              </button>
            ))}
          </div>
          <select
            aria-label="Wrapped card theme"
            value={cardTheme}
            onChange={(e) => setCardTheme(e.target.value as CardThemeKey)}
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs"
          >
            {Object.entries(CARD_THEMES).map(([k, v]) => (
              <option key={k} value={k}>{v.label}</option>
            ))}
          </select>
          <input
            type="text"
            value={displayName}
            onChange={(e) => setDisplayName(e.target.value)}
            placeholder="Optional display name"
            className="px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs w-40"
          />
          <label className="inline-flex items-center gap-1.5 text-xs text-[var(--ink-muted)] cursor-pointer mr-1">
            <input type="checkbox" checked={anon} onChange={(e) => setAnon(e.target.checked)} className="accent-[var(--accent)]" />
            Hide projects
          </label>
          <button type="button" onClick={downloadPng} disabled={!cur} className="btn-tactile btn-tactile-primary">
            <ImageIcon className="w-3.5 h-3.5" />
            Export PNG (1200×630)
          </button>
          <button type="button" onClick={downloadSvg} disabled={!cur} className="btn-tactile">
            <Download className="w-3.5 h-3.5" />
            SVG
          </button>
        </div>
      </div>

      {cur ? (
        <section className="max-w-3xl mx-auto">
          <div
            className="rounded-2xl p-8 sm:p-14 min-h-[340px] flex flex-col justify-between transition-colors"
            style={{ background: palette.card, color: palette.fg, border: `1px solid ${palette.border}` }}
          >
            <div className="font-mono-tech text-xs font-semibold tracking-widest" style={{ color: palette.accent }}>
              {cur.k}
            </div>
            <div className="my-8">
              <div className="font-editorial text-5xl sm:text-7xl font-bold tracking-tight break-words">{cur.big}</div>
              <p className="text-base sm:text-lg mt-3" style={{ color: palette.muted }}>{cur.sub}</p>
            </div>
            <div className="flex items-center justify-between text-xs font-mono-tech" style={{ color: palette.muted }}>
              <span>{attribution}</span>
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

"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Download, ShieldCheck } from "lucide-react";
import { formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet, buildFilterQueryString } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";

type ReportKind = "week" | "agent" | "models" | "savings";

export default function ReportsPage() {
  const { filters } = useGlobalFilters();
  const [kind, setKind] = useState<ReportKind>("week");
  const [brandLabel, setBrandLabel] = useState("AgentScope");
  const [showAttribution, setShowAttribution] = useState(true);
  const [overview, setOverview] = useState<{
    totals: { sessions: number; activeDays: number; inputTokens: number | null; outputTokens: number | null; cacheReadTokens: number | null; estimatedUsd: number | null };
    agents: Array<{ agentId: string; sessions: number; estimatedUsd: number | null }>;
    models: Array<{ model: string; requests: number; estimatedUsd: number }>;
  } | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  const load = useCallback(async () => {
    const qs = buildFilterQueryString(filters);
    const [ov, h] = await Promise.all([
      apiGet<typeof overview>(`/api/overview${qs}`),
      apiGet<{ branding?: { appName?: string } }>("/api/health"),
    ]);
    setOverview(ov);
    if (h.branding?.appName) setBrandLabel(h.branding.appName);
  }, [filters]);

  useEffect(() => {
    load();
  }, [load]);

  const downloadSvg = () => {
    if (!svgRef.current) return;
    const serialized = new XMLSerializer().serializeToString(svgRef.current);
    const blob = new Blob([serialized], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `agentscope-${kind}-report.svg`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const downloadPng = () => {
    if (!svgRef.current) return;
    const serialized = new XMLSerializer().serializeToString(svgRef.current);
    const img = new Image();
    const svgBlob = new Blob([serialized], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(svgBlob);
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = 1200;
      canvas.height = 675;
      const ctx = canvas.getContext("2d");
      if (ctx) {
        ctx.drawImage(img, 0, 0, 1200, 675);
        canvas.toBlob((pngBlob) => {
          if (!pngBlob) return;
          const pUrl = URL.createObjectURL(pngBlob);
          const a = document.createElement("a");
          a.href = pUrl;
          a.download = `agentscope-${kind}-report.png`;
          a.click();
          URL.revokeObjectURL(pUrl);
        }, "image/png");
      }
      URL.revokeObjectURL(url);
    };
    img.src = url;
  };

  const t = overview?.totals;
  const totalTok =
    t && (t.inputTokens !== null || t.outputTokens !== null)
      ? (t.inputTokens || 0) + (t.outputTokens || 0) + (t.cacheReadTokens || 0)
      : null;
  const topAgent = overview?.agents?.[0];
  const topModel = overview?.models?.[0];

  const titleByKind: Record<ReportKind, string> = {
    week: "My AI Coding Digest",
    agent: "My Most-Used Coding Agent",
    models: "My Model Usage Distribution",
    savings: "Workload Valuation Snapshot",
  };

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Shareable Editorial Reports</h1>
          <p className="text-sm text-[var(--ink-muted)] mt-1 flex items-center gap-1.5">
            <ShieldCheck className="w-4 h-4 shrink-0" />
            Privacy-safe preview: usernames, local paths, prompts, source code, and private project names are hidden.
          </p>
        </div>
        <div className="flex gap-2">
          <button type="button" onClick={downloadSvg} className="btn-tactile">
            <Download className="w-4 h-4" />
            Export SVG
          </button>
          <button type="button" onClick={downloadPng} className="btn-tactile btn-tactile-primary">
            <Download className="w-4 h-4" />
            Export PNG
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-3 mb-5 text-xs">
        <div className="inline-flex p-0.5 rounded-lg border border-[var(--border)] bg-[var(--surface)]">
          {(
            [
              ["week", "Digest"],
              ["agent", "Top Agent"],
              ["models", "Models"],
              ["savings", "Valuation"],
            ] as const
          ).map(([k, lbl]) => (
            <button
              key={k}
              type="button"
              onClick={() => setKind(k)}
              className={`px-3 py-1.5 rounded-md font-medium cursor-pointer ${
                kind === k ? "bg-[var(--ink)] text-[var(--canvas)]" : "text-[var(--ink-muted)]"
              }`}
            >
              {lbl}
            </button>
          ))}
        </div>

        <label className="inline-flex items-center gap-1.5 text-[var(--ink-muted)] cursor-pointer">
          <input
            type="checkbox"
            checked={showAttribution}
            onChange={(e) => setShowAttribution(e.target.checked)}
            className="accent-[var(--accent)]"
          />
          Show {brandLabel} attribution
        </label>
      </div>

      {/* Live SVG Export Preview */}
      <div className="panel-surface p-4 overflow-hidden">
        <svg
          ref={svgRef}
          viewBox="0 0 1200 675"
          className="w-full h-auto rounded-lg border border-[var(--border)]"
          xmlns="http://www.w3.org/2000/svg"
        >
          <rect width="1200" height="675" fill="#F7F6F2" />
          <rect x="44" y="44" width="1112" height="587" rx="22" fill="#FFFFFF" stroke="#E0E3DC" strokeWidth="2" />

          <rect x="84" y="84" width="252" height="34" rx="17" fill="#DCE9C9" />
          <text x="104" y="106" fill="#243D1A" fontSize="15" fontWeight="600" fontFamily="sans-serif">
            PERSONAL AI OBSERVATORY
          </text>

          <text x="84" y="172" fill="#20231F" fontSize="42" fontWeight="700" fontFamily="sans-serif">
            {titleByKind[kind]}
          </text>
          <text x="84" y="210" fill="#666C65" fontSize="20" fontFamily="sans-serif">
            Local telemetry · Zero prompts or workspace paths included
          </text>

          {/* 3 Pastel Editorial Stat Cards */}
          <rect x="84" y="260" width="320" height="175" rx="16" fill="#DCE9C9" />
          <text x="110" y="302" fill="#243D1A" fontSize="16" fontWeight="600" fontFamily="sans-serif">OBSERVED TOKENS</text>
          <text x="110" y="366" fill="#20231F" fontSize="46" fontWeight="700" fontFamily="monospace">
            {formatTokens(totalTok)}
          </text>
          <text x="110" y="408" fill="#243D1A" fontSize="16" fontFamily="sans-serif">
            {t ? `${t.sessions} sessions · ${t.activeDays} active days` : "No sessions yet"}
          </text>

          <rect x="440" y="260" width="320" height="175" rx="16" fill="#D5E7F2" />
          <text x="466" y="302" fill="#173D55" fontSize="16" fontWeight="600" fontFamily="sans-serif">TOP CODING AGENT</text>
          <text x="466" y="366" fill="#20231F" fontSize="36" fontWeight="700" fontFamily="monospace">
            {topAgent ? topAgent.agentId : "Unavailable"}
          </text>
          <text x="466" y="408" fill="#173D55" fontSize="16" fontFamily="sans-serif">
            {topAgent ? `${topAgent.sessions} sessions` : "—"}
          </text>

          <rect x="796" y="260" width="320" height="175" rx="16" fill="#F5D8BD" />
          <text x="822" y="302" fill="#5D300D" fontSize="16" fontWeight="600" fontFamily="sans-serif">API-EQUIVALENT VALUE</text>
          <text x="822" y="366" fill="#20231F" fontSize="46" fontWeight="700" fontFamily="monospace">
            {formatUsd(t?.estimatedUsd)}
          </text>
          <text x="822" y="408" fill="#5D300D" fontSize="16" fontFamily="sans-serif">
            {topModel ? `Top model: ${topModel.model}` : "List-price workload estimate"}
          </text>

          {/* Top models bar strip */}
          <rect x="84" y="470" width="1032" height="90" rx="14" fill="#F7F6F2" stroke="#E0E3DC" />
          <text x="110" y="505" fill="#666C65" fontSize="15" fontWeight="600" fontFamily="sans-serif">
            MODEL MIX: {(overview?.models || []).slice(0, 3).map((m) => `${m.model} (${m.requests})`).join("  ·  ") || "No model data"}
          </text>
          <text x="110" y="538" fill="#8C9289" fontSize="14" fontFamily="sans-serif">
            Note: API-equivalent valuation does not represent subscription billing or task quality.
          </text>

          {showAttribution && (
            <text x="1116" y="606" textAnchor="end" fill="#666C65" fontSize="15" fontWeight="600" fontFamily="sans-serif">
              Generated locally with {brandLabel}
            </text>
          )}
        </svg>
      </div>
    </ShellFrame>
  );
}

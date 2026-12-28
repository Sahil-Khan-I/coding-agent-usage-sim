"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Archive, Download, FileText, Image as ImageIcon, ShieldCheck } from "lucide-react";
import { formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet, buildFilterQueryString } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";

type CardTemplate = "month" | "billion" | "api_value" | "top_agents" | "cloud_local";
type AspectKey = "square" | "landscape" | "portrait";

const ASPECT_DIMS: Record<AspectKey, { w: number; h: number; label: string }> = {
  square: { w: 1080, h: 1080, label: "Square (1080×1080)" },
  landscape: { w: 1200, h: 630, label: "Landscape (1200×630)" },
  portrait: { w: 1080, h: 1350, label: "Portrait (1080×1350)" },
};

const ZIP_OPTIONS = [
  "report.md",
  "report.pdf",
  "report.html",
  "usage.csv",
  "sessions.csv",
  "models.csv",
  "pricing.json",
  "methodology.md",
];

export default function ReportsPage() {
  const { filters } = useGlobalFilters();
  const [tab, setTab] = useState<"reports" | "cards">("reports");

  // Editorial Report State
  const [template, setTemplate] = useState("personal_usage");
  const [period, setPeriod] = useState("lifetime");
  const [paperSize, setPaperSize] = useState<"letter" | "A4">("letter");
  const [compact, setCompact] = useState(false);
  const [hideSensitive, setHideSensitive] = useState(true);
  const [customTitle, setCustomTitle] = useState("");
  const [excludedSections, setExcludedSections] = useState<string[]>([]);
  const [selectedZipFiles, setSelectedZipFiles] = useState<string[]>(ZIP_OPTIONS);
  const [previewMd, setPreviewMd] = useState("");
  const [busy, setBusy] = useState(false);

  // Share Card State
  const [cardKind, setCardKind] = useState<CardTemplate>("month");
  const [aspect, setAspect] = useState<AspectKey>("landscape");
  const [cardTheme, setCardTheme] = useState<"light" | "dark">("light");
  const [anonymousMode, setAnonymousMode] = useState(true);
  const [showModelsMetric, setShowModelsMetric] = useState(true);
  const [overview, setOverview] = useState<{
    totals: { sessions: number; activeDays: number; inputTokens: number | null; outputTokens: number | null; cacheReadTokens: number | null; estimatedUsd: number | null };
    agents: Array<{ agentId: string; sessions: number; estimatedUsd: number | null }>;
    models: Array<{ model: string; requests: number; estimatedUsd: number }>;
  } | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  const reportPayload = useCallback(
    () => ({
      template,
      period,
      dateFrom: filters.dateFrom,
      dateTo: filters.dateTo,
      agentId: filters.agentId,
      model: filters.model,
      projectId: filters.projectId,
      customTitle: customTitle.trim() || null,
      hideSensitiveProjects: hideSensitive,
      compact,
      paperSize,
      excludeSections: excludedSections,
      includeSimulated: Boolean(filters.includeSimulated),
      zipFiles: selectedZipFiles,
    }),
    [template, period, filters, customTitle, hideSensitive, compact, paperSize, excludedSections, selectedZipFiles]
  );

  const loadPreview = useCallback(async () => {
    const res = await fetch("/api/reports/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(reportPayload()),
    });
    if (res.ok) {
      const data = (await res.json()) as { markdown: string };
      setPreviewMd(data.markdown);
    }
  }, [reportPayload]);

  const loadOverview = useCallback(async () => {
    const qs = buildFilterQueryString(filters);
    const ov = await apiGet<typeof overview>(`/api/overview${qs}`);
    setOverview(ov);
  }, [filters]);

  useEffect(() => {
    loadPreview();
    loadOverview();
  }, [loadPreview, loadOverview]);

  const downloadBlob = async (endpoint: string, filename: string) => {
    setBusy(true);
    try {
      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(reportPayload()),
      });
      if (!res.ok) return;
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
    } finally {
      setBusy(false);
    }
  };

  const toggleSection = (sec: string) => {
    setExcludedSections((prev) => (prev.includes(sec) ? prev.filter((s) => s !== sec) : [...prev, sec]));
  };

  const toggleZipFile = (f: string) => {
    setSelectedZipFiles((prev) => (prev.includes(f) ? prev.filter((x) => x !== f) : [...prev, f]));
  };

  const downloadCardSvg = () => {
    if (!svgRef.current) return;
    const serialized = new XMLSerializer().serializeToString(svgRef.current);
    const blob = new Blob([serialized], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `agentscope-card-${cardKind}-${aspect}.svg`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const downloadCardPng = () => {
    if (!svgRef.current) return;
    const dims = ASPECT_DIMS[aspect];
    const serialized = new XMLSerializer().serializeToString(svgRef.current);
    const img = new Image();
    const svgBlob = new Blob([serialized], { type: "image/svg+xml;charset=utf-8" });
    const url = URL.createObjectURL(svgBlob);
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = dims.w;
      canvas.height = dims.h;
      const ctx = canvas.getContext("2d");
      if (ctx) {
        ctx.drawImage(img, 0, 0, dims.w, dims.h);
        canvas.toBlob((pngBlob) => {
          if (!pngBlob) return;
          const pUrl = URL.createObjectURL(pngBlob);
          const a = document.createElement("a");
          a.href = pUrl;
          a.download = `agentscope-card-${cardKind}-${aspect}.png`;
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
  const dims = ASPECT_DIMS[aspect];
  const isDark = cardTheme === "dark";
  const bg = isDark ? "#141613" : "#F8F7F2";
  const cardBg = isDark ? "#1B1E1A" : "#FFFFFF";
  const ink = isDark ? "#EDEFE9" : "#20231F";
  const muted = isDark ? "#A2A89F" : "#5B615A";

  const cardTitles: Record<CardTemplate, string> = {
    month: "My month in AI coding",
    billion: `${formatTokens(totalTok)} tokens observed`,
    api_value: "API-equivalent coding valuation",
    top_agents: "My most-used coding agents",
    cloud_local: "Cloud vs local inference footprint",
  };

  return (
    <ShellFrame onScanCompleted={() => { loadPreview(); loadOverview(); }}>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Reports, PDF &amp; Shareable Cards</h1>
          <p className="text-sm text-[var(--ink-muted)] mt-1 flex items-center gap-1.5">
            <ShieldCheck className="w-4 h-4 shrink-0" />
            Generated 100% locally. Raw prompts, source code, and workspace paths are excluded by default.
          </p>
        </div>
        <div className="inline-flex p-0.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs">
          <button type="button" onClick={() => setTab("reports")} className={`px-3 py-1.5 rounded-md font-medium flex items-center gap-1.5 cursor-pointer ${tab === "reports" ? "bg-[var(--ink)] text-[var(--canvas)]" : "text-[var(--ink-muted)]"}`}>
            <FileText className="w-3.5 h-3.5" /> Editorial Reports
          </button>
          <button type="button" onClick={() => setTab("cards")} className={`px-3 py-1.5 rounded-md font-medium flex items-center gap-1.5 cursor-pointer ${tab === "cards" ? "bg-[var(--ink)] text-[var(--canvas)]" : "text-[var(--ink-muted)]"}`}>
            <ImageIcon className="w-3.5 h-3.5" /> Share Cards
          </button>
        </div>
      </div>

      {tab === "reports" ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
          <section className="lg:col-span-5 panel-surface p-5 space-y-4 text-xs">
            <h2 className="text-base font-semibold">Report Configuration</h2>

            <div className="grid grid-cols-2 gap-2.5">
              <label className="space-y-1">
                <span className="text-[var(--ink-muted)] block">Template</span>
                <select value={template} onChange={(e) => setTemplate(e.target.value)} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                  <option value="personal_usage">Personal AI Usage Report</option>
                  <option value="ai_economics">AI Economics Report</option>
                  <option value="developer_research">Developer Research Report</option>
                  <option value="project_usage">Project Usage Report</option>
                </select>
              </label>

              <label className="space-y-1">
                <span className="text-[var(--ink-muted)] block">Period</span>
                <select value={period} onChange={(e) => setPeriod(e.target.value)} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                  <option value="today">Today</option>
                  <option value="7d">Last 7 days</option>
                  <option value="30d">Last 30 days</option>
                  <option value="month">Calendar month</option>
                  <option value="year">Calendar year</option>
                  <option value="lifetime">Lifetime</option>
                  <option value="custom">Use global filter range</option>
                </select>
              </label>

              <label className="space-y-1">
                <span className="text-[var(--ink-muted)] block">PDF Paper Size</span>
                <select value={paperSize} onChange={(e) => setPaperSize(e.target.value as "letter" | "A4")} className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                  <option value="letter">US Letter</option>
                  <option value="A4">A4</option>
                </select>
              </label>

              <label className="space-y-1">
                <span className="text-[var(--ink-muted)] block">Custom Title</span>
                <input value={customTitle} onChange={(e) => setCustomTitle(e.target.value)} placeholder="Optional override" className="w-full px-2 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]" />
              </label>
            </div>

            <div className="flex flex-wrap gap-4">
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={hideSensitive} onChange={(e) => setHideSensitive(e.target.checked)} className="accent-[var(--accent)]" />
                Anonymize project names
              </label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={compact} onChange={(e) => setCompact(e.target.checked)} className="accent-[var(--accent)]" />
                Compact mode
              </label>
            </div>

            <div>
              <div className="font-medium text-[var(--ink-muted)] mb-1.5">Exclude Sections</div>
              <div className="flex flex-wrap gap-2">
                {["summary", "models", "subscriptions", "projects", "simulation", "methodology"].map((sec) => (
                  <label key={sec} className="inline-flex items-center gap-1 px-2 py-1 rounded bg-[var(--surface-inset)] cursor-pointer capitalize">
                    <input type="checkbox" checked={excludedSections.includes(sec)} onChange={() => toggleSection(sec)} className="accent-[var(--accent)]" />
                    {sec}
                  </label>
                ))}
              </div>
            </div>

            <div>
              <div className="font-medium text-[var(--ink-muted)] mb-1.5">ZIP Archive Contents</div>
              <div className="grid grid-cols-2 gap-1.5">
                {ZIP_OPTIONS.map((zf) => (
                  <label key={zf} className="inline-flex items-center gap-1.5 font-mono-tech cursor-pointer">
                    <input type="checkbox" checked={selectedZipFiles.includes(zf)} onChange={() => toggleZipFile(zf)} className="accent-[var(--accent)]" />
                    {zf}
                  </label>
                ))}
              </div>
            </div>

            <div className="pt-2 flex flex-wrap gap-2">
              <button type="button" disabled={busy} onClick={() => downloadBlob("/api/reports/pdf", `agentscope-${template}.pdf`)} className="btn-tactile btn-tactile-primary">
                <Download className="w-3.5 h-3.5" /> Download PDF
              </button>
              <button type="button" disabled={busy} onClick={() => downloadBlob("/api/reports/markdown", `agentscope-${template}.md`)} className="btn-tactile">
                Markdown
              </button>
              <button type="button" disabled={busy} onClick={() => downloadBlob("/api/reports/html", `agentscope-${template}.html`)} className="btn-tactile">
                HTML
              </button>
              <button type="button" disabled={busy || selectedZipFiles.length === 0} onClick={() => downloadBlob("/api/reports/zip", `agentscope-${template}-bundle.zip`)} className="btn-tactile">
                <Archive className="w-3.5 h-3.5" /> ZIP Bundle
              </button>
            </div>
          </section>

          <section className="lg:col-span-7 panel-surface p-5">
            <div className="flex items-center justify-between mb-3">
              <h2 className="text-base font-semibold">Live Report Preview (GitHub Markdown)</h2>
              <span className="text-xs text-[var(--ink-muted)]">{paperSize} · {compact ? "Compact" : "Detailed"}</span>
            </div>
            <pre className="p-4 rounded-lg bg-[var(--surface-inset)] text-xs font-mono-tech whitespace-pre-wrap max-h-[540px] overflow-y-auto leading-relaxed">
              {previewMd || "Generating preview..."}
            </pre>
          </section>
        </div>
      ) : (
        <div className="space-y-5">
          <div className="panel-surface p-4 flex flex-wrap items-center justify-between gap-3 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <select value={cardKind} onChange={(e) => setCardKind(e.target.value as CardTemplate)} className="px-2.5 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                <option value="month">My month in AI coding</option>
                <option value="billion">Token milestone card</option>
                <option value="api_value">API-equivalent valuation</option>
                <option value="top_agents">Most-used coding agents</option>
                <option value="cloud_local">Cloud vs local footprint</option>
              </select>
              <select value={aspect} onChange={(e) => setAspect(e.target.value as AspectKey)} className="px-2.5 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                {Object.entries(ASPECT_DIMS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </select>
              <select value={cardTheme} onChange={(e) => setCardTheme(e.target.value as "light" | "dark")} className="px-2.5 py-1.5 rounded border border-[var(--border)] bg-[var(--surface)]">
                <option value="light">Light editorial</option>
                <option value="dark">Dark editorial</option>
              </select>
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={anonymousMode} onChange={(e) => setAnonymousMode(e.target.checked)} className="accent-[var(--accent)]" />
                Anonymous mode
              </label>
              <label className="inline-flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={showModelsMetric} onChange={(e) => setShowModelsMetric(e.target.checked)} className="accent-[var(--accent)]" />
                Show model mix
              </label>
            </div>
            <div className="flex gap-2">
              <button type="button" onClick={downloadCardSvg} className="btn-tactile"><Download className="w-3.5 h-3.5" /> SVG</button>
              <button type="button" onClick={downloadCardPng} className="btn-tactile btn-tactile-primary"><Download className="w-3.5 h-3.5" /> PNG</button>
            </div>
          </div>

          <div className="panel-surface p-4 flex justify-center">
            <svg
              ref={svgRef}
              viewBox={`0 0 ${dims.w} ${dims.h}`}
              style={{ maxHeight: "620px", width: "auto", maxWidth: "100%" }}
              xmlns="http://www.w3.org/2000/svg"
            >
              <rect width={dims.w} height={dims.h} fill={bg} />
              <rect x="44" y="44" width={dims.w - 88} height={dims.h - 88} rx="22" fill={cardBg} stroke={isDark ? "#2B3029" : "#E1E3DC"} strokeWidth="2" />
              <rect x="84" y="84" width="256" height="34" rx="17" fill="#BDE8C8" />
              <text x="104" y="106" fill="#1A4027" fontSize="14" fontWeight="700" fontFamily="sans-serif">
                AGENTSCOPE · LOCAL OBSERVATORY
              </text>
              <text x="84" y="170" fill={ink} fontSize="42" fontWeight="700" fontFamily="sans-serif">
                {cardTitles[cardKind]}
              </text>
              <text x="84" y="208" fill={muted} fontSize="19" fontFamily="sans-serif">
                {anonymousMode ? "Anonymous mode · Zero workspace paths or prompts" : "Observed local coding telemetry"}
              </text>

              <rect x="84" y="254" width={(dims.w - 208) / 2} height="165" rx="16" fill="#BDE8C8" />
              <text x="108" y="294" fill="#1A4027" fontSize="15" fontWeight="700" fontFamily="sans-serif">OBSERVED TOKENS</text>
              <text x="108" y="356" fill="#1A4027" fontSize="44" fontWeight="700" fontFamily="monospace">{formatTokens(totalTok)}</text>
              <text x="108" y="394" fill="#1A4027" fontSize="15" fontFamily="sans-serif">{t ? `${t.sessions} sessions · ${t.activeDays} active days` : "—"}</text>

              <rect x={124 + (dims.w - 208) / 2} y="254" width={(dims.w - 208) / 2} height="165" rx="16" fill="#BFD9F5" />
              <text x={148 + (dims.w - 208) / 2} y="294" fill="#153C63" fontSize="15" fontWeight="700" fontFamily="sans-serif">API-EQUIVALENT VALUE</text>
              <text x={148 + (dims.w - 208) / 2} y="356" fill="#153C63" fontSize="44" fontWeight="700" fontFamily="monospace">{formatUsd(t?.estimatedUsd)}</text>
              <text x={148 + (dims.w - 208) / 2} y="394" fill="#153C63" fontSize="15" fontFamily="sans-serif">Top agent: {topAgent ? topAgent.agentId : "Unavailable"}</text>

              {showModelsMetric && (
                <>
                  <rect x="84" y="446" width={dims.w - 168} height="86" rx="14" fill={isDark ? "#222620" : "#F8F7F2"} stroke={isDark ? "#2B3029" : "#E1E3DC"} />
                  <text x="108" y="482" fill={muted} fontSize="15" fontWeight="600" fontFamily="sans-serif">
                    MODELS: {(overview?.models || []).slice(0, 3).map((m) => `${m.model} (${m.requests})`).join("  ·  ") || "No model data"}
                  </text>
                  <text x="108" y="512" fill={muted} fontSize="13" fontFamily="sans-serif">
                    API-equivalent valuation uses public list rates; subscription billing is separate.
                  </text>
                </>
              )}
            </svg>
          </div>
        </div>
      )}
    </ShellFrame>
  );
}

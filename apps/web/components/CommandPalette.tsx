"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { Search, ArrowRight, Terminal, FolderGit2, Bot, Cpu, Layers, Palette, RefreshCw } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { apiGet } from "@/lib/api";

interface PaletteItem {
  id: string;
  kind: "page" | "session" | "project" | "agent" | "model" | "action";
  label: string;
  sub: string;
  href?: string;
  run?: () => void;
}

const STATIC_PAGES: PaletteItem[] = [
  { id: "nav-overview", kind: "page", label: "Overview", sub: "Primary usage & cost observatory", href: "/" },
  { id: "nav-activity", kind: "page", label: "Live Activity", sub: "Real-time telemetry terminal & event stream", href: "/activity" },
  { id: "nav-explorer", kind: "page", label: "Cost Explorer", sub: "Request-level formulas & pricing provenance", href: "/explorer" },
  { id: "nav-costs", kind: "page", label: "Subscriptions & Costs", sub: "Subscription economics, break-even & pricing registry", href: "/costs" },
  { id: "nav-simulator", kind: "page", label: "Substitution Simulator", sub: "Hybrid model routing & task evaluations", href: "/simulator" },
  { id: "nav-local", kind: "page", label: "Local vs Cloud Economics", sub: "Apple Silicon, Ollama, MLX, llama.cpp ownership", href: "/local" },
  { id: "nav-agents", kind: "page", label: "Agents", sub: "Side-by-side agent comparison & matrix", href: "/agents" },
  { id: "nav-sessions", kind: "page", label: "Sessions", sub: "Interactive session profiler & timelines", href: "/sessions" },
  { id: "nav-projects", kind: "page", label: "Projects", sub: "Repository grouping & git activity", href: "/projects" },
  { id: "nav-models", kind: "page", label: "Models", sub: "Model distribution & provider share", href: "/models" },
  { id: "nav-context", kind: "page", label: "Context Profiler", sub: "Window breakdown & inefficiency detectors", href: "/context" },
  { id: "nav-research", kind: "page", label: "Research Workspace", sub: "Distributions, clusters & Parquet/CSV export", href: "/research" },
  { id: "nav-notebooks", kind: "page", label: "Research Notebooks", sub: "Reproducible local analytical investigations", href: "/notebooks" },
  { id: "nav-reports", kind: "page", label: "Reports Studio", sub: "PDF, Markdown, ZIP bundles & PNG/SVG cards", href: "/reports" },
  { id: "nav-wrapped", kind: "page", label: "AI Wrapped", sub: "Personal AI coding recap slides & exports", href: "/wrapped" },
  { id: "nav-sources", kind: "page", label: "Data Sources", sub: "26 agent integrations, scan transparency & setup guides", href: "/data-sources" },
  { id: "nav-dq", kind: "page", label: "Data Quality & Provenance", sub: "Pricing coverage, unknown models & parser health", href: "/data-quality" },
  { id: "nav-settings", kind: "page", label: "Settings", sub: "Scan scope, custom directories, privacy & reset", href: "/settings" },
  { id: "nav-onboarding", kind: "page", label: "Onboarding & Discovery", sub: "Consent & local agent discovery", href: "/onboarding" },
];

export function CommandPalette({
  open,
  onClose,
  linkWithFilters,
  onTriggerScan,
  onSwitchTheme,
}: {
  open: boolean;
  onClose: () => void;
  linkWithFilters: (p: string) => string;
  onTriggerScan?: () => void;
  onSwitchTheme?: (themeId: string) => void;
}) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [dynamicItems, setDynamicItems] = useState<PaletteItem[]>([]);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    let active = true;
    Promise.all([
      apiGet<{ items: Array<{ sessionId: string; agentId: string; primaryModel: string | null; projectName: string | null }> }>(
        "/api/sessions?limit=25&includeSimulated=true"
      ).catch(() => ({ items: [] })),
      apiGet<{ projects: Array<{ projectId: string; name: string; sessions: number }> }>(
        "/api/projects?includeSimulated=true"
      ).catch(() => ({ projects: [] })),
      apiGet<{ models: Array<{ model: string; provider: string | null; requests: number }> }>(
        "/api/overview?includeSimulated=true"
      ).catch(() => ({ models: [] })),
    ]).then(([sessRes, projRes, ovRes]) => {
      if (!active) return;
      const items: PaletteItem[] = [];
      for (const s of sessRes.items) {
        items.push({
          id: `s-${s.sessionId}`,
          kind: "session",
          label: s.sessionId,
          sub: `${s.agentId} · ${s.primaryModel || "metadata"} · ${s.projectName || "no project"}`,
          href: `/sessions/${encodeURIComponent(s.sessionId)}`,
        });
      }
      for (const p of projRes.projects) {
        items.push({
          id: `p-${p.projectId}`,
          kind: "project",
          label: p.name,
          sub: `${p.sessions} sessions`,
          href: `/projects?project=${encodeURIComponent(p.projectId)}`,
        });
      }
      for (const m of ovRes.models) {
        items.push({
          id: `m-${m.model}`,
          kind: "model",
          label: m.model,
          sub: `${m.provider || "unknown"} · ${m.requests} requests`,
          href: `/models?model=${encodeURIComponent(m.model)}`,
        });
      }
      setDynamicItems(items);
    });
    return () => {
      active = false;
    };
  }, [open]);

  const actionItems = useMemo<PaletteItem[]>(() => {
    const acts: PaletteItem[] = [];
    if (onTriggerScan) {
      acts.push({
        id: "act-scan",
        kind: "action",
        label: "Action: Run Incremental Scan",
        sub: "Scan local coding agent logs for new sessions",
        run: onTriggerScan,
      });
    }
    if (onSwitchTheme) {
      for (const [tid, tlabel] of [
        ["dark", "Theme: Dark · Graphite Lime"],
        ["current", "Theme: Light · Ivory Sage"],
        ["nord", "Theme: Nord"],
        ["dracula", "Theme: Dracula"],
      ] as const) {
        acts.push({
          id: `act-theme-${tid}`,
          kind: "action",
          label: tlabel,
          sub: "Switch observatory color theme",
          run: () => onSwitchTheme(tid),
        });
      }
    }
    return acts;
  }, [onTriggerScan, onSwitchTheme]);

  const filtered = useMemo(() => {
    const all = [...STATIC_PAGES, ...actionItems, ...dynamicItems];
    const q = query.trim().toLowerCase();
    if (!q) return all.slice(0, 14);
    return all
      .filter((item) => item.label.toLowerCase().includes(q) || item.sub.toLowerCase().includes(q))
      .slice(0, 16);
  }, [actionItems, dynamicItems, query]);

  const iconFor = (kind: PaletteItem["kind"]) => {
    if (kind === "session") return <Terminal className="w-4 h-4 text-[var(--ink-muted)]" />;
    if (kind === "project") return <FolderGit2 className="w-4 h-4 text-[var(--ink-muted)]" />;
    if (kind === "agent") return <Bot className="w-4 h-4 text-[var(--ink-muted)]" />;
    if (kind === "model") return <Cpu className="w-4 h-4 text-[var(--ink-muted)]" />;
    if (kind === "action") return <Palette className="w-4 h-4 text-[var(--accent)]" />;
    return <Layers className="w-4 h-4 text-[var(--ink-muted)]" />;
  };

  const executeItem = (item: PaletteItem) => {
    if (item.run) item.run();
    else if (item.href) router.push(linkWithFilters(item.href));
    onClose();
  };

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.14 }}
          className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh] px-4 bg-black/35 backdrop-blur-[2px]"
          onClick={onClose}
        >
          <motion.div
            initial={{ opacity: 0, y: -8, scale: 0.985 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6, scale: 0.985 }}
            transition={{ type: "spring", stiffness: 460, damping: 34 }}
            className="w-full max-w-xl panel-surface overflow-hidden"
            style={{ boxShadow: "var(--shadow-popover)" }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center gap-3 px-4 py-3 border-b border-[var(--border)]">
              <Search className="w-4 h-4 text-[var(--ink-muted)] shrink-0" />
              <input
                autoFocus
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") onClose();
                  if (e.key === "Enter" && filtered[0]) {
                    executeItem(filtered[0]);
                  }
                }}
                placeholder="Jump to view, session ID, project, or model..."
                className="w-full bg-transparent text-sm text-[var(--ink)] placeholder:text-[var(--ink-faint)] outline-none"
              />
              <kbd className="font-mono-tech text-[11px] px-1.5 py-0.5 rounded border border-[var(--border)] text-[var(--ink-muted)]">
                ESC
              </kbd>
            </div>
            <div className="max-h-80 overflow-y-auto py-1.5">
              {filtered.length === 0 ? (
                <div className="px-4 py-8 text-center text-sm text-[var(--ink-muted)]">
                  No matching destinations, sessions, projects, or models.
                </div>
              ) : (
                filtered.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => executeItem(item)}
                    className="w-full flex items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-[var(--surface-inset)] transition-colors cursor-pointer"
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      {iconFor(item.kind)}
                      <div className="min-w-0">
                        <div className="text-sm font-medium text-[var(--ink)] truncate">{item.label}</div>
                        <div className="text-xs text-[var(--ink-muted)] truncate">{item.sub}</div>
                      </div>
                    </div>
                    <ArrowRight className="w-3.5 h-3.5 text-[var(--ink-faint)] shrink-0" />
                  </button>
                ))
              )}
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

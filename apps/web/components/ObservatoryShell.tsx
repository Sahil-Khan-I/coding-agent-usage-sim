"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import {
  BookOpen,
  Bot,
  ChevronDown,
  ChevronRight,
  Coins,
  Cpu,
  Database,
  Download,
  FlaskConical,
  FolderGit2,
  HardDrive,
  Layers,
  LayoutDashboard,
  ListTree,
  Menu,
  Palette,
  PanelLeftClose,
  PanelLeftOpen,
  Pause,
  Play,
  Radio,
  RefreshCw,
  Search,
  Settings,
  Share2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Terminal,
  X,
} from "lucide-react";
import type { ScanProgress } from "@agentscope/schemas";
import { apiGet, apiPost, type GlobalFilterParams } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { CommandPalette } from "@/components/CommandPalette";

interface NavItem {
  href: string;
  label: string;
  icon: typeof LayoutDashboard;
}

const NAV_GROUPS: Array<{ title: string; collapsible?: boolean; items: NavItem[] }> = [
  {
    title: "Observe",
    items: [
      { href: "/", label: "Overview", icon: LayoutDashboard },
      { href: "/activity", label: "Activity", icon: Radio },
      { href: "/agents", label: "Agents", icon: Bot },
      { href: "/sessions", label: "Sessions", icon: Terminal },
      { href: "/projects", label: "Projects", icon: FolderGit2 },
      { href: "/models", label: "Models", icon: Cpu },
    ],
  },
  {
    title: "Analyze",
    items: [
      { href: "/costs", label: "Costs & Subs", icon: Coins },
      { href: "/reports", label: "Reports", icon: Share2 },
      { href: "/wrapped", label: "AI Wrapped", icon: Sparkles },
    ],
  },
  {
    title: "Advanced",
    collapsible: true,
    items: [
      { href: "/explorer", label: "Cost Explorer", icon: ListTree },
      { href: "/context", label: "Context", icon: Layers },
      { href: "/simulator", label: "Simulator", icon: SlidersHorizontal },
      { href: "/local", label: "Local vs Cloud", icon: HardDrive },
      { href: "/research", label: "Research", icon: FlaskConical },
      { href: "/notebooks", label: "Notebooks", icon: BookOpen },
      { href: "/data-sources", label: "Data Sources", icon: Database },
      { href: "/data-quality", label: "Data Quality", icon: ShieldCheck },
      { href: "/settings", label: "Settings", icon: Settings },
    ],
  },
];

const DATE_PRESETS: Array<{ value: GlobalFilterParams["preset"]; label: string }> = [
  { value: "today", label: "Today" },
  { value: "yesterday", label: "Yesterday" },
  { value: "7d", label: "7d" },
  { value: "30d", label: "30d" },
  { value: "month", label: "Month" },
  { value: "all", label: "All time" },
  { value: "custom", label: "Custom" },
];

const THEME_OPTIONS = [
  { id: "dark", label: "Dark · Graphite Lime" },
  { id: "current", label: "Light · Ivory Sage" },
  { id: "nord", label: "Nord" },
  { id: "dracula", label: "Dracula" },
] as const;

type ThemeId = (typeof THEME_OPTIONS)[number]["id"];

function isThemeId(value: string | null): value is ThemeId {
  return THEME_OPTIONS.some((option) => option.id === value);
}

function ThemePicker({
  theme,
  onChange,
}: {
  theme: ThemeId;
  onChange: (theme: ThemeId) => void;
}) {
  return (
    <label className="inline-flex items-center gap-1.5 px-2 py-1.5 rounded-[7px] border border-[var(--border)] bg-[var(--surface)] text-[var(--ink-muted)]">
      <Palette className="w-3.5 h-3.5 shrink-0" aria-hidden="true" />
      <select
        aria-label="Choose color theme"
        value={theme}
        onChange={(event) => {
          const next = THEME_OPTIONS.find((option) => option.id === event.currentTarget.value);
          if (next) onChange(next.id);
        }}
        className="max-w-[145px] bg-transparent text-[11px] text-[var(--ink)] outline-none cursor-pointer"
      >
        {THEME_OPTIONS.map((option) => (
          <option key={option.id} value={option.id}>{option.label}</option>
        ))}
      </select>
    </label>
  );
}

export function ObservatoryShell({
  children,
  onScanCompleted,
}: {
  children: ReactNode;
  onScanCompleted?: () => void;
}) {
  const pathname = usePathname();
  const { filters, setFilters, linkWithFilters } = useGlobalFilters();
  const [theme, setTheme] = useState<ThemeId>("dark");
  const [collapsed, setCollapsed] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [brandName, setBrandName] = useState("AgentScope");
  const [engineOnline, setEngineOnline] = useState<boolean | null>(null);
  const [lastScanSummary, setLastScanSummary] = useState<string | null>(null);
  const [watcherPaused, setWatcherPaused] = useState(false);
  const [scanProg, setScanProg] = useState<ScanProgress | null>(null);
  const [scanning, setScanning] = useState(false);
  const [agentOptions, setAgentOptions] = useState<Array<{ agentId: string; name: string }>>([]);
  const [projectOptions, setProjectOptions] = useState<Array<{ projectId: string; name: string }>>([]);
  const [modelOptions, setModelOptions] = useState<string[]>([]);

  useEffect(() => {
    const savedTheme = typeof window !== "undefined" ? localStorage.getItem("agentscope-theme") : null;
    const initialTheme = isThemeId(savedTheme)
      ? savedTheme
      : savedTheme === "light"
        ? "current"
        : "dark";
    setTheme(initialTheme);
    document.documentElement.setAttribute("data-theme", initialTheme);
    const savedCol = typeof window !== "undefined" ? localStorage.getItem("agentscope-sidebar-collapsed") : null;
    if (savedCol === "1") setCollapsed(true);
  }, []);

  useEffect(() => {
    const advItems = NAV_GROUPS.find((g) => g.collapsible)?.items || [];
    if (advItems.some((item) => pathname.startsWith(item.href))) {
      setAdvancedOpen(true);
    }
  }, [pathname]);

  const applyTheme = (next: ThemeId) => {
    setTheme(next);
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("agentscope-theme", next);
  };

  const toggleCollapsed = () => {
    setCollapsed((prev) => {
      const next = !prev;
      localStorage.setItem("agentscope-sidebar-collapsed", next ? "1" : "0");
      return next;
    });
  };

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      } else if (e.key === "[" && !["INPUT", "TEXTAREA", "SELECT"].includes((e.target as HTMLElement)?.tagName || "")) {
        e.preventDefault();
        toggleCollapsed();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const loadMetadata = () => {
    apiGet<{
      branding?: { appName?: string };
      watcherPaused?: boolean;
      eventsCount?: number;
      sessionsCount?: number;
      lastScan?: { finished_at?: string; mode?: string } | null;
    }>("/api/health")
      .then((h) => {
        setEngineOnline(true);
        if (h.branding?.appName) setBrandName(h.branding.appName);
        if (typeof h.watcherPaused === "boolean") setWatcherPaused(h.watcherPaused);
        if (h.eventsCount != null && h.sessionsCount != null) {
          setLastScanSummary(`${h.eventsCount.toLocaleString()} ev · ${h.sessionsCount.toLocaleString()} sess`);
        }
      })
      .catch(() => setEngineOnline(false));
    apiGet<{ installations: Array<{ agentId: string; name: string }> }>("/api/settings")
      .then((s) => setAgentOptions(s.installations.map((i) => ({ agentId: i.agentId, name: i.name }))))
      .catch(() => {});
    apiGet<{ projects: Array<{ projectId: string; name: string }> }>("/api/projects?includeSimulated=true")
      .then((p) => setProjectOptions(p.projects))
      .catch(() => {});
    apiGet<{ models: Array<{ model: string }> }>("/api/overview?includeSimulated=true")
      .then((o) => setModelOptions(o.models.map((m) => m.model)))
      .catch(() => {});
  };

  useEffect(() => {
    loadMetadata();
  }, [pathname]);

  const triggerScan = (mode: "incremental" | "full" = "incremental") => {
    if (scanning) return;
    setScanning(true);
    setScanProg({
      runId: "live",
      status: "running",
      agentsDiscovered: 0,
      filesExamined: 0,
      sessionsImported: 0,
      eventsProcessed: 0,
      unsupportedRecords: 0,
      elapsedMs: 0,
      currentAgent: mode === "full" ? "Full re-index..." : "Discovering...",
      error: null,
    });
    const es = new EventSource(`/api/scan/stream?mode=${mode}`);
    es.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data) as ScanProgress;
        setScanProg(data);
        if (data.status === "completed" || data.status === "failed") {
          es.close();
          setScanning(false);
          loadMetadata();
          onScanCompleted?.();
        }
      } catch {
        es.close();
        setScanning(false);
      }
    };
    es.onerror = () => {
      es.close();
      setScanning(false);
    };
  };

  const toggleWatcher = async () => {
    if (watcherPaused) {
      await apiPost("/api/watcher/resume");
      setWatcherPaused(false);
    } else {
      await apiPost("/api/watcher/pause");
      setWatcherPaused(true);
    }
  };

  const renderNav = (compact: boolean, onClickItem?: () => void) => (
    <nav className="flex-1 overflow-y-auto space-y-4 pr-0.5" aria-label="Primary navigation">
      {NAV_GROUPS.map((group) => {
        const isCollapsedGroup = Boolean(group.collapsible && !advancedOpen && !compact);
        return (
          <div key={group.title}>
            {!compact && (
              group.collapsible ? (
                <button
                  type="button"
                  onClick={() => setAdvancedOpen((v) => !v)}
                  className="w-full flex items-center justify-between px-2.5 mb-1 text-[10px] font-semibold uppercase tracking-[0.09em] text-[var(--ink-faint)] hover:text-[var(--ink-muted)] cursor-pointer"
                >
                  <span>{group.title}</span>
                  {advancedOpen ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
                </button>
              ) : (
                <div className="px-2.5 mb-1 text-[10px] font-semibold uppercase tracking-[0.09em] text-[var(--ink-faint)]">
                  {group.title}
                </div>
              )
            )}
            {!isCollapsedGroup && (
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
                  return (
                    <Link
                      key={item.href}
                      href={linkWithFilters(item.href)}
                      onClick={onClickItem}
                      title={compact ? item.label : undefined}
                      aria-current={active ? "page" : undefined}
                      className={`flex items-center ${compact ? "justify-center px-2" : "gap-2.5 px-2.5"} py-1.5 rounded-[7px] text-[13px] transition-colors ${
                        active
                          ? "bg-[var(--sage)] text-[var(--sage-ink)] font-semibold"
                          : "text-[var(--ink-muted)] hover:text-[var(--ink)] hover:bg-[var(--surface-inset)]"
                      }`}
                    >
                      <Icon className="w-[15px] h-[15px] shrink-0" />
                      {!compact && <span className="truncate">{item.label}</span>}
                    </Link>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </nav>
  );

  const brandMark = (
    <svg viewBox="0 0 64 64" fill="none" className="w-7 h-7 shrink-0" aria-hidden="true">
      <rect width="64" height="64" rx="16" fill="#111311" />
      <rect x="2.5" y="2.5" width="59" height="59" rx="13.5" stroke="#2a2f28" strokeWidth="2" />
      <circle cx="32" cy="32" r="19" stroke="#a3e635" strokeWidth="3" strokeDasharray="86 24" strokeLinecap="round" />
      <circle cx="32" cy="32" r="11" stroke="#f59e0b" strokeWidth="2.5" opacity="0.92" />
      <circle cx="32" cy="32" r="3.5" fill="#a3e635" />
    </svg>
  );

  return (
    <div className="min-h-screen flex flex-col lg:flex-row bg-[var(--canvas)] text-[var(--ink)]">
      {/* Collapsible Native Desktop Sidebar */}
      <aside
        className={`hidden lg:flex lg:flex-col shrink-0 border-r border-[var(--border)] bg-[var(--surface)] ${
          collapsed ? "lg:w-[62px] px-2" : "lg:w-[224px] px-3"
        } py-3.5 transition-[width] duration-150 sticky top-0 h-screen`}
      >
        <div className={`flex items-center ${collapsed ? "justify-center" : "justify-between px-1.5"} mb-3.5`}>
          <Link href={linkWithFilters("/")} className="flex items-center gap-2 min-w-0">
            {brandMark}
            {!collapsed && (
              <div className="min-w-0">
                <div className="text-[13px] font-semibold tracking-tight leading-none truncate">{brandName}</div>
                <div className="text-[10px] text-[var(--ink-faint)] mt-0.5 truncate">Local Observatory</div>
              </div>
            )}
          </Link>
          {!collapsed && (
            <button
              type="button"
              onClick={toggleCollapsed}
              title="Collapse sidebar ([)"
              aria-label="Collapse sidebar"
              className="p-1 rounded hover:bg-[var(--surface-inset)] text-[var(--ink-faint)] cursor-pointer"
            >
              <PanelLeftClose className="w-3.5 h-3.5" />
            </button>
          )}
        </div>

        {collapsed && (
          <button
            type="button"
            onClick={toggleCollapsed}
            title="Expand sidebar ([)"
            aria-label="Expand sidebar"
            className="mb-3 mx-auto p-1.5 rounded-md hover:bg-[var(--surface-inset)] text-[var(--ink-muted)] cursor-pointer"
          >
            <PanelLeftOpen className="w-4 h-4" />
          </button>
        )}

        <button
          type="button"
          onClick={() => setPaletteOpen(true)}
          aria-label="Open global search"
          className={`flex items-center ${collapsed ? "justify-center px-0" : "justify-between px-2.5"} w-full py-1.5 mb-3.5 rounded-[7px] border border-[var(--border)] bg-[var(--canvas)] text-xs text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors cursor-pointer`}
        >
          <span className="flex items-center gap-2">
            <Search className="w-3.5 h-3.5" />
            {!collapsed && <span>Search...</span>}
          </span>
          {!collapsed && <kbd className="font-mono-tech text-[10px] px-1 py-0.5 rounded bg-[var(--surface-inset)]">⌘K</kbd>}
        </button>

        {renderNav(collapsed)}

        <div className="pt-3 mt-3 border-t border-[var(--border)] space-y-2">
          {!collapsed && (
            <div className="flex items-center gap-1.5 px-2 text-[11px] text-[var(--ink-muted)]">
              <span className={`status-dot ${engineOnline === false ? "bg-[var(--danger)]" : "bg-[var(--accent)]"}`} />
              <span className="truncate">{engineOnline === false ? "Engine offline" : "Engine live"}</span>
            </div>
          )}
          {!collapsed && lastScanSummary && (
            <div className="px-2 text-[10px] font-mono-tech text-[var(--ink-faint)] truncate">{lastScanSummary}</div>
          )}
          <div className={`flex items-center ${collapsed ? "justify-center" : "justify-between px-2"}`}>
            {!collapsed && (
              <Link href="/onboarding" className="text-[11px] text-[var(--ink-muted)] hover:text-[var(--ink)]">
                Onboarding →
              </Link>
            )}
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Native-Style Top Toolbar */}
        <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--canvas)]/95 backdrop-blur-sm px-4 lg:px-6 py-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 lg:hidden">
              <button
                type="button"
                onClick={() => setMobileNavOpen(true)}
                className="btn-tactile px-2 py-1.5"
                aria-label="Open menu"
              >
                <Menu className="w-4 h-4" />
              </button>
              <span className="text-sm font-semibold">{brandName}</span>
            </div>

            {/* Persistent Filters */}
            <div className="flex flex-wrap items-center gap-1.5 max-w-full">
              <div className="inline-flex items-center p-0.5 rounded-[7px] border border-[var(--border)] bg-[var(--surface)] max-w-full overflow-x-auto">
                {DATE_PRESETS.map((p) => {
                  const selected = filters.preset === p.value;
                  return (
                    <button
                      key={p.value}
                      type="button"
                      onClick={() => setFilters({ preset: p.value })}
                      className={`px-2 py-1 rounded-[5px] text-[11px] font-medium whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
                        selected
                          ? "bg-[var(--ink)] text-[var(--canvas)]"
                          : "text-[var(--ink-muted)] hover:text-[var(--ink)]"
                      }`}
                    >
                      {p.label}
                    </button>
                  );
                })}
              </div>

              {filters.preset === "custom" && (
                <div className="flex items-center gap-1 text-xs">
                  <input
                    type="date"
                    value={filters.dateFrom || ""}
                    onChange={(e) => setFilters({ dateFrom: e.target.value })}
                    className="px-2 py-1 rounded-[6px] border border-[var(--border)] bg-[var(--surface)] text-xs"
                  />
                  <span className="text-[var(--ink-faint)]">→</span>
                  <input
                    type="date"
                    value={filters.dateTo || ""}
                    onChange={(e) => setFilters({ dateTo: e.target.value })}
                    className="px-2 py-1 rounded-[6px] border border-[var(--border)] bg-[var(--surface)] text-xs"
                  />
                </div>
              )}

              <select
                aria-label="Filter by agent"
                value={filters.agentId || ""}
                onChange={(e) => setFilters({ agentId: e.target.value || undefined })}
                className="px-2 py-1 rounded-[7px] border border-[var(--border)] bg-[var(--surface)] text-[11px] text-[var(--ink)]"
              >
                <option value="">All agents</option>
                {agentOptions.map((a) => (
                  <option key={a.agentId} value={a.agentId}>{a.name}</option>
                ))}
              </select>

              <select
                aria-label="Filter by model"
                value={filters.model || ""}
                onChange={(e) => setFilters({ model: e.target.value || undefined })}
                className="hidden sm:block px-2 py-1 rounded-[7px] border border-[var(--border)] bg-[var(--surface)] text-[11px] text-[var(--ink)] max-w-[150px]"
              >
                <option value="">All models</option>
                {modelOptions.map((m) => (
                  <option key={m} value={m}>{m}</option>
                ))}
              </select>

              <select
                aria-label="Filter by project"
                value={filters.projectId || ""}
                onChange={(e) => setFilters({ projectId: e.target.value || undefined })}
                className="hidden md:block px-2 py-1 rounded-[7px] border border-[var(--border)] bg-[var(--surface)] text-[11px] text-[var(--ink)] max-w-[160px]"
              >
                <option value="">All projects</option>
                {projectOptions.map((p) => (
                  <option key={p.projectId} value={p.projectId}>{p.name}</option>
                ))}
              </select>
            </div>

            {/* Right Toolbar Actions */}
            <div className="flex items-center gap-1.5">
              <label className="hidden xl:inline-flex items-center gap-1.5 text-[11px] text-[var(--ink-muted)] cursor-pointer select-none mr-1">
                <input
                  type="checkbox"
                  checked={Boolean(filters.includeSimulated)}
                  onChange={(e) => setFilters({ includeSimulated: e.target.checked })}
                  className="accent-[var(--accent)]"
                />
                Demo
              </label>

              <ThemePicker theme={theme} onChange={applyTheme} />

              <button
                type="button"
                onClick={toggleWatcher}
                className="btn-tactile px-2 py-1.5 text-[11px]"
                title={watcherPaused ? "Resume live watcher" : "Pause live watcher"}
              >
                {watcherPaused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                <span className="hidden sm:inline">{watcherPaused ? "Paused" : "Live"}</span>
              </button>

              <button
                type="button"
                onClick={() => triggerScan("incremental")}
                disabled={scanning}
                className="btn-tactile btn-tactile-primary px-2.5 py-1.5 text-[11px]"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${scanning ? "animate-spin" : ""}`} />
                <span className="hidden sm:inline">{scanning ? "Scanning..." : "Scan"}</span>
              </button>

              <Link
                href={linkWithFilters("/reports")}
                className="btn-tactile px-2 py-1.5 text-[11px] hidden md:inline-flex"
                title="Open Reports Studio"
              >
                <Download className="w-3.5 h-3.5" />
                <span>Export</span>
              </Link>
            </div>
          </div>

          {scanProg && scanProg.status === "running" && (
            <div className="mt-2 px-3 py-1.5 rounded-[7px] bg-[var(--sage)] text-[var(--sage-ink)] text-xs flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium">{scanProg.currentAgent || "Scanning local logs..."}</span>
              <span className="font-mono-tech text-[11px]">
                {scanProg.agentsDiscovered} agents · {scanProg.filesExamined} files · {scanProg.eventsProcessed.toLocaleString()} parsed · {scanProg.elapsedMs}ms
              </span>
            </div>
          )}
        </header>

        <main className="flex-1 w-full max-w-[1440px] mx-auto px-4 lg:px-7 py-6 min-w-0">
          {children}
        </main>
      </div>

      {/* Mobile Navigation Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/30" onClick={() => setMobileNavOpen(false)} />
          <div className="relative z-10 w-68 max-w-[82vw] bg-[var(--surface)] border-r border-[var(--border)] p-4 flex flex-col h-full">
            <div className="flex items-center justify-between mb-4">
              <span className="font-semibold flex items-center gap-2">
                {brandMark}
                {brandName}
              </span>
              <button
                type="button"
                onClick={() => setMobileNavOpen(false)}
                className="btn-tactile px-2 py-1"
                aria-label="Close menu"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            {renderNav(false, () => setMobileNavOpen(false))}
          </div>
        </div>
      )}

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        linkWithFilters={linkWithFilters}
        onTriggerScan={() => triggerScan("incremental")}
        onSwitchTheme={(next) => {
          if (isThemeId(next)) applyTheme(next);
        }}
      />
    </div>
  );
}

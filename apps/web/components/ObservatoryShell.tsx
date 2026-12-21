"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import {
  Activity,
  Bot,
  Coins,
  Cpu,
  FlaskConical,
  FolderGit2,
  HardDrive,
  Layers,
  LayoutDashboard,
  ListTree,
  Menu,
  Moon,
  Pause,
  Play,
  RefreshCw,
  Search,
  Settings,
  Share2,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
  Terminal,
  X,
} from "lucide-react";
import type { ScanProgress } from "@agentscope/schemas";
import { apiGet, apiPost, type GlobalFilterParams } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { CommandPalette } from "@/components/CommandPalette";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/explorer", label: "Cost Explorer", icon: ListTree },
  { href: "/costs", label: "Subscriptions & Costs", icon: Coins },
  { href: "/simulator", label: "Simulator", icon: SlidersHorizontal },
  { href: "/local", label: "Local vs Cloud", icon: HardDrive },
  { href: "/agents", label: "Agents", icon: Bot },
  { href: "/sessions", label: "Sessions", icon: Terminal },
  { href: "/projects", label: "Projects", icon: FolderGit2 },
  { href: "/models", label: "Models", icon: Cpu },
  { href: "/context", label: "Context", icon: Layers },
  { href: "/research", label: "Research", icon: FlaskConical },
  { href: "/reports", label: "Reports & Cards", icon: Share2 },
  { href: "/data-quality", label: "Data Quality", icon: ShieldCheck },
  { href: "/settings", label: "Settings", icon: Settings },
];

const DATE_PRESETS: Array<{ value: GlobalFilterParams["preset"]; label: string }> = [
  { value: "today", label: "Today" },
  { value: "yesterday", label: "Yesterday" },
  { value: "7d", label: "7d" },
  { value: "30d", label: "30d" },
  { value: "month", label: "This month" },
  { value: "all", label: "All time" },
  { value: "custom", label: "Custom" },
];

export function ObservatoryShell({
  children,
  onScanCompleted,
}: {
  children: ReactNode;
  onScanCompleted?: () => void;
}) {
  const pathname = usePathname();
  const { filters, setFilters, linkWithFilters } = useGlobalFilters();
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [brandName, setBrandName] = useState("AgentScope");
  const [watcherPaused, setWatcherPaused] = useState(false);
  const [scanProg, setScanProg] = useState<ScanProgress | null>(null);
  const [scanning, setScanning] = useState(false);
  const [agentOptions, setAgentOptions] = useState<Array<{ agentId: string; name: string }>>([]);
  const [projectOptions, setProjectOptions] = useState<Array<{ projectId: string; name: string }>>([]);
  const [modelOptions, setModelOptions] = useState<string[]>([]);

  useEffect(() => {
    const saved = typeof window !== "undefined" ? localStorage.getItem("agentscope-theme") : null;
    if (saved === "dark" || (!saved && window.matchMedia?.("(prefers-color-scheme: dark)").matches)) {
      setTheme("dark");
      document.documentElement.setAttribute("data-theme", "dark");
    }
  }, []);

  const toggleTheme = () => {
    const next = theme === "light" ? "dark" : "light";
    setTheme(next);
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("agentscope-theme", next);
  };

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const loadMetadata = () => {
    apiGet<{ branding?: { appName?: string }; watcherPaused?: boolean }>("/api/health")
      .then((h) => {
        if (h.branding?.appName) setBrandName(h.branding.appName);
        if (typeof h.watcherPaused === "boolean") setWatcherPaused(h.watcherPaused);
      })
      .catch(() => {});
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

  const triggerScan = () => {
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
      currentAgent: "Discovering...",
      error: null,
    });
    const es = new EventSource("/api/scan/stream");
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

  return (
    <div className="min-h-screen flex flex-col lg:flex-row bg-[var(--canvas)] text-[var(--ink)]">
      {/* Desktop Rail */}
      <aside className="hidden lg:flex lg:flex-col lg:w-56 shrink-0 border-r border-[var(--border)] bg-[var(--surface-raised)] px-3 py-4">
        <div className="flex items-center justify-between px-2 mb-5">
          <Link href={linkWithFilters("/")} className="flex items-center gap-2.5 group">
            <span className="w-7 h-7 rounded-lg flex items-center justify-center bg-[var(--sage)] text-[var(--sage-ink)] border border-[var(--border-strong)]">
              <Activity className="w-4 h-4" />
            </span>
            <div>
              <div className="text-sm font-semibold tracking-tight leading-none">{brandName}</div>
              <div className="text-[11px] text-[var(--ink-muted)] mt-0.5">Local Observatory</div>
            </div>
          </Link>
        </div>

        <button
          type="button"
          onClick={() => setPaletteOpen(true)}
          className="flex items-center justify-between w-full px-2.5 py-1.5 mb-4 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs text-[var(--ink-muted)] hover:border-[var(--border-strong)] transition-colors cursor-pointer"
        >
          <span className="flex items-center gap-2">
            <Search className="w-3.5 h-3.5" />
            Search...
          </span>
          <kbd className="font-mono-tech text-[10px] px-1 py-0.5 rounded bg-[var(--surface-inset)]">⌘K</kbd>
        </button>

        <nav className="flex-1 space-y-0.5">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={linkWithFilters(item.href)}
                className={`flex items-center gap-2.5 px-2.5 py-1.5 rounded-lg text-[13px] transition-colors ${
                  active
                    ? "bg-[var(--sage)] text-[var(--sage-ink)] font-semibold"
                    : "text-[var(--ink-muted)] hover:text-[var(--ink)] hover:bg-[var(--surface-inset)]"
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="pt-3 mt-3 border-t border-[var(--border)] space-y-2">
          <Link
            href="/onboarding"
            className="block px-2.5 py-1.5 text-xs text-[var(--ink-muted)] hover:text-[var(--ink)] rounded-lg hover:bg-[var(--surface-inset)]"
          >
            First-run discovery →
          </Link>
          <div className="flex items-center justify-between px-2 text-[11px] text-[var(--ink-faint)]">
            <span>100% local · loopback</span>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label="Toggle color theme"
              className="p-1.5 rounded-md hover:bg-[var(--surface-inset)] text-[var(--ink-muted)] cursor-pointer"
            >
              {theme === "light" ? <Moon className="w-3.5 h-3.5" /> : <Sun className="w-3.5 h-3.5" />}
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Top Global Filter & Action Bar */}
        <header className="sticky top-0 z-30 border-b border-[var(--border)] bg-[var(--canvas)]/95 backdrop-blur-sm px-4 lg:px-7 py-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2.5">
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

            {/* Date Segmented Control */}
            <div className="flex flex-wrap items-center gap-1.5 max-w-full">
              <div className="inline-flex items-center p-0.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] max-w-full overflow-x-auto">
                {DATE_PRESETS.map((p) => {
                  const selected = filters.preset === p.value;
                  return (
                    <button
                      key={p.value}
                      type="button"
                      onClick={() => setFilters({ preset: p.value })}
                      className={`px-2.5 py-1 rounded-md text-xs font-medium whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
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
                    className="px-2 py-1 rounded-md border border-[var(--border)] bg-[var(--surface)] text-xs"
                  />
                  <span className="text-[var(--ink-faint)]">→</span>
                  <input
                    type="date"
                    value={filters.dateTo || ""}
                    onChange={(e) => setFilters({ dateTo: e.target.value })}
                    className="px-2 py-1 rounded-md border border-[var(--border)] bg-[var(--surface)] text-xs"
                  />
                </div>
              )}

              {/* Agent filter */}
              <select
                aria-label="Filter by agent"
                value={filters.agentId || ""}
                onChange={(e) => setFilters({ agentId: e.target.value || undefined })}
                className="px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs text-[var(--ink)]"
              >
                <option value="">All agents</option>
                {agentOptions.map((a) => (
                  <option key={a.agentId} value={a.agentId}>
                    {a.name}
                  </option>
                ))}
              </select>

              {/* Model filter */}
              <select
                aria-label="Filter by model"
                value={filters.model || ""}
                onChange={(e) => setFilters({ model: e.target.value || undefined })}
                className="hidden sm:block px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs text-[var(--ink)] max-w-[160px]"
              >
                <option value="">All models</option>
                {modelOptions.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>

              {/* Project filter */}
              <select
                aria-label="Filter by project"
                value={filters.projectId || ""}
                onChange={(e) => setFilters({ projectId: e.target.value || undefined })}
                className="hidden md:block px-2.5 py-1 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs text-[var(--ink)] max-w-[170px]"
              >
                <option value="">All projects</option>
                {projectOptions.map((p) => (
                  <option key={p.projectId} value={p.projectId}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>

            {/* Right Controls */}
            <div className="flex items-center gap-2">
              <label className="hidden xl:inline-flex items-center gap-1.5 text-xs text-[var(--ink-muted)] cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={Boolean(filters.includeSimulated)}
                  onChange={(e) => setFilters({ includeSimulated: e.target.checked })}
                  className="accent-[var(--accent)]"
                />
                Show simulated demo
              </label>
              <button
                type="button"
                onClick={toggleWatcher}
                title={watcherPaused ? "Resume live watcher" : "Pause live watcher"}
                className="btn-tactile px-2.5 py-1.5 text-xs"
              >
                {watcherPaused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
                <span className="hidden sm:inline">{watcherPaused ? "Paused" : "Live"}</span>
              </button>
              <button
                type="button"
                onClick={triggerScan}
                disabled={scanning}
                className="btn-tactile btn-tactile-primary px-3 py-1.5 text-xs"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${scanning ? "animate-spin" : ""}`} />
                <span>{scanning ? "Scanning..." : "Rescan"}</span>
              </button>
              <button
                type="button"
                onClick={toggleTheme}
                aria-label="Toggle theme"
                className="lg:hidden btn-tactile px-2 py-1.5"
              >
                {theme === "light" ? <Moon className="w-3.5 h-3.5" /> : <Sun className="w-3.5 h-3.5" />}
              </button>
            </div>
          </div>

          {/* Live real progress strip (no fake percentages) */}
          {scanProg && (
            <div className="mt-2 px-3 py-1.5 rounded-lg bg-[var(--surface)] border border-[var(--border)] flex flex-wrap items-center justify-between gap-2 text-xs">
              <div className="flex items-center gap-2">
                <span className={`pastel-pill ${scanProg.status === "completed" ? "pill-sage" : "pill-butter"}`}>
                  {scanProg.status === "running" ? `Scanning ${scanProg.currentAgent || ""}` : `Scan ${scanProg.status}`}
                </span>
                <span className="font-mono-tech text-[var(--ink-muted)]">
                  {scanProg.agentsDiscovered} agents · {scanProg.filesExamined} files · {scanProg.sessionsImported} sessions ·{" "}
                  {scanProg.eventsProcessed.toLocaleString()} events · {scanProg.unsupportedRecords} unsupported ·{" "}
                  {scanProg.elapsedMs}ms
                </span>
              </div>
              {scanProg.status !== "running" && (
                <button
                  type="button"
                  onClick={() => setScanProg(null)}
                  className="text-[var(--ink-faint)] hover:text-[var(--ink)] cursor-pointer"
                >
                  Dismiss
                </button>
              )}
            </div>
          )}
        </header>

        <main className="flex-1 px-4 lg:px-7 py-6 max-w-[1380px] w-full mx-auto">{children}</main>
      </div>

      {/* Mobile Drawer */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/35" onClick={() => setMobileNavOpen(false)} />
          <div className="relative z-10 w-64 bg-[var(--surface)] border-r border-[var(--border)] p-4 flex flex-col">
            <div className="flex items-center justify-between mb-4">
              <span className="font-semibold text-sm">{brandName}</span>
              <button type="button" onClick={() => setMobileNavOpen(false)} className="p-1">
                <X className="w-4 h-4" />
              </button>
            </div>
            <nav className="space-y-1 flex-1 overflow-y-auto">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={linkWithFilters(item.href)}
                    onClick={() => setMobileNavOpen(false)}
                    className={`flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm ${
                      active ? "bg-[var(--sage)] text-[var(--sage-ink)] font-semibold" : "text-[var(--ink-muted)]"
                    }`}
                  >
                    <Icon className="w-4 h-4" />
                    <span>{item.label}</span>
                  </Link>
                );
              })}
            </nav>
          </div>
        </div>
      )}

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} linkWithFilters={linkWithFilters} />
    </div>
  );
}

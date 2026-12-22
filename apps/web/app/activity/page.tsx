"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { Pause, Play, Radio, RefreshCw, Search } from "lucide-react";
import { formatDurationMs, formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";

interface LiveEventItem {
  id: string;
  agentId: string;
  provider: string | null;
  model: string | null;
  sessionId: string;
  projectName: string | null;
  timestamp: string;
  durationMs: number | null;
  eventType: string;
  inputTokens: number | null;
  outputTokens: number | null;
  cacheReadTokens: number | null;
  reasoningTokens: number | null;
  estimatedUsd: number | null;
  pricingConfidence: string | null;
  measurement: string;
  status: string | null;
  freshness: "live" | "imported";
}

export default function ActivityPage() {
  const { filters } = useGlobalFilters();
  const [items, setItems] = useState<LiveEventItem[]>([]);
  const [paused, setPaused] = useState(false);
  const [search, setSearch] = useState("");
  const [eventType, setEventType] = useState("");
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const qs = new URLSearchParams();
    qs.set("limit", "100");
    if (filters.agentId) qs.set("agentId", filters.agentId);
    if (filters.includeSimulated) qs.set("includeSimulated", "true");
    if (eventType) qs.set("eventType", eventType);
    if (search.trim()) qs.set("search", search.trim());
    try {
      const res = await apiGet<{ items: LiveEventItem[] }>(`/api/activity/live?${qs.toString()}`);
      setItems((prev) => {
        const map = new Map<string, LiveEventItem>();
        for (const it of res.items) map.set(it.id, it);
        for (const old of prev) {
          if (!map.has(old.id) && map.size < 120 && !search && !eventType) map.set(old.id, old);
        }
        return Array.from(map.values())
          .sort((a, b) => (a.timestamp < b.timestamp ? 1 : -1))
          .slice(0, 120);
      });
      setLastUpdated(new Date().toLocaleTimeString());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load activity stream");
    }
  }, [filters.agentId, filters.includeSimulated, eventType, search]);

  useEffect(() => {
    load();
    if (paused) return;
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, [load, paused]);

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="flex flex-wrap items-end justify-between gap-3 mb-5">
        <div>
          <div className="flex items-center gap-2 mb-1.5">
            <span className={`pastel-pill ${paused ? "pill-butter" : "pill-mint"}`}>
              <Radio className="w-3 h-3" />
              {paused ? "Stream paused" : "Watching local index (5s poll)"}
            </span>
            {lastUpdated && <span className="text-[11px] font-mono-tech text-[var(--ink-faint)]">Updated {lastUpdated}</span>}
          </div>
          <h1 className="font-editorial text-3xl font-semibold">Activity Stream</h1>
          <p className="text-xs text-[var(--ink-muted)] mt-1">
            Recent indexed events across your local agents. Live activity reflects actual scanned records — nothing is simulated when idle.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={() => setPaused((v) => !v)} className="btn-tactile">
            {paused ? <Play className="w-3.5 h-3.5" /> : <Pause className="w-3.5 h-3.5" />}
            {paused ? "Resume" : "Pause"}
          </button>
          <button type="button" onClick={load} className="btn-tactile btn-tactile-primary">
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {error && <div className="mb-4 p-3 rounded-lg bg-[var(--danger-bg)] text-[var(--danger)] text-xs">{error}</div>}

      <div className="flex flex-wrap items-center gap-2 mb-4">
        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--ink-faint)]" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Filter by model, session ID, or type..."
            className="w-full pl-8 pr-3 py-1.5 text-xs rounded-[7px] border border-[var(--border)] bg-[var(--surface)]"
          />
        </div>
        <select
          aria-label="Filter event type"
          value={eventType}
          onChange={(e) => setEventType(e.target.value)}
          className="px-2.5 py-1.5 text-xs rounded-[7px] border border-[var(--border)] bg-[var(--surface)]"
        >
          <option value="">All event types</option>
          <option value="model_request">Model requests</option>
          <option value="tool_call">Tool calls</option>
          <option value="file_read">File reads</option>
          <option value="file_write">File edits</option>
          <option value="command">Commands</option>
          <option value="error">Errors</option>
          <option value="retry">Retries</option>
        </select>
      </div>

      <section className="panel-surface overflow-x-auto">
        <table className="w-full text-xs">
          <thead className="bg-[var(--surface-inset)] text-[var(--ink-muted)] text-[11px]">
            <tr>
              <th className="text-left px-3 py-2.5">Timestamp</th>
              <th className="text-left px-3 py-2.5">Agent / Model</th>
              <th className="text-left px-3 py-2.5">Event</th>
              <th className="text-left px-3 py-2.5">Project</th>
              <th className="text-right px-3 py-2.5">Tokens (In / CR / Out)</th>
              <th className="text-right px-3 py-2.5">Duration</th>
              <th className="text-right px-3 py-2.5">API-Equiv</th>
              <th className="text-center px-3 py-2.5">Origin</th>
            </tr>
          </thead>
          <tbody>
            {items.length === 0 ? (
              <tr>
                <td colSpan={8} className="px-4 py-10 text-center text-[var(--ink-muted)]">
                  No matching events indexed yet. Run a scan or adjust your filters.
                </td>
              </tr>
            ) : (
              items.map((ev) => (
                <tr key={ev.id} className="border-t border-[var(--border)] hover:bg-[var(--surface-inset)]/50">
                  <td className="px-3 py-2 font-mono-tech whitespace-nowrap text-[var(--ink-muted)]">
                    {ev.timestamp.replace("T", " ").slice(0, 19)}
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <Link href={`/sessions/${encodeURIComponent(ev.sessionId)}`} className="font-mono-tech font-medium hover:text-[var(--accent)]">
                      {ev.agentId} · {ev.model || "—"}
                    </Link>
                  </td>
                  <td className="px-3 py-2">
                    <span className={`pastel-pill ${ev.eventType === "error" ? "pill-peach" : "pill-sage"}`}>{ev.eventType}</span>
                  </td>
                  <td className="px-3 py-2 text-[var(--ink-muted)] truncate max-w-[140px]">{ev.projectName || "—"}</td>
                  <td className="px-3 py-2 text-right font-mono-tech whitespace-nowrap">
                    {formatTokens(ev.inputTokens)} / {formatTokens(ev.cacheReadTokens)} / {formatTokens(ev.outputTokens)}
                  </td>
                  <td className="px-3 py-2 text-right font-mono-tech">{formatDurationMs(ev.durationMs)}</td>
                  <td className="px-3 py-2 text-right font-mono-tech font-medium">
                    {ev.estimatedUsd == null ? "Unavailable" : formatUsd(ev.estimatedUsd)}
                  </td>
                  <td className="px-3 py-2 text-center">
                    <span className={`pastel-pill ${ev.freshness === "live" ? "pill-mint" : "pill-sky"}`}>{ev.freshness}</span>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </ShellFrame>
  );
}

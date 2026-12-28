"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { Search, ChevronLeft, ChevronRight } from "lucide-react";
import { formatDurationMs, formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet, buildFilterQueryString } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";

interface SessionSummary {
  sessionId: string;
  agentId: string;
  projectName: string | null;
  startedAt: string | null;
  durationMs: number | null;
  primaryModel: string | null;
  measurement: string;
  modelRequests: number;
  toolCalls: number;
  errors: number;
  inputTokens: number | null;
  outputTokens: number | null;
  cacheReadTokens: number | null;
  estimatedUsd: number | null;
}

export default function SessionsPage() {
  const { filters, linkWithFilters } = useGlobalFilters();
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const [total, setTotal] = useState(0);
  const [items, setItems] = useState<SessionSummary[]>([]);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const limit = 25;

  const toggleCompare = (sid: string) => {
    setCompareIds((prev) => {
      if (prev.includes(sid)) return prev.filter((id) => id !== sid);
      if (prev.length >= 2) return [prev[1], sid];
      return [...prev, sid];
    });
  };

  const comparedSessions = compareIds
    .map((id) => items.find((s) => s.sessionId === id))
    .filter((s): s is SessionSummary => Boolean(s));

  const load = useCallback(async () => {
    const baseQs = buildFilterQueryString(filters);
    const sp = new URLSearchParams(baseQs.replace(/^\?/, ""));
    sp.set("limit", String(limit));
    sp.set("offset", String(page * limit));
    if (search.trim()) sp.set("search", search.trim());
    const res = await apiGet<{ total: number; items: SessionSummary[] }>(`/api/sessions?${sp.toString()}`);
    setTotal(res.total);
    setItems(res.items);
  }, [filters, page, search]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Sessions Explorer</h1>
          <p className="text-sm text-[var(--ink-muted)]">
            {total.toLocaleString()} sessions sorted by estimated expenditure. Click any session to open its timeline profiler.
          </p>
        </div>
        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] w-full sm:w-72">
          <Search className="w-4 h-4 text-[var(--ink-muted)]" />
          <input
            value={search}
            onChange={(e) => {
              setPage(0);
              setSearch(e.target.value);
            }}
            placeholder="Filter session ID, model, project..."
            className="bg-transparent text-sm outline-none w-full"
          />
        </div>
      </div>

      {comparedSessions.length === 2 && (
        <section className="panel-surface p-4 mb-5">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-semibold">Side-by-Side Session Comparison</h2>
            <button type="button" onClick={() => setCompareIds([])} className="btn-tactile text-xs px-2 py-1">
              Clear Comparison
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
            {comparedSessions.map((cs) => {
              const tok =
                cs.inputTokens !== null || cs.outputTokens !== null
                  ? (cs.inputTokens || 0) + (cs.outputTokens || 0) + (cs.cacheReadTokens || 0)
                  : null;
              return (
                <div key={cs.sessionId} className="p-3 rounded-lg bg-[var(--surface-inset)] border border-[var(--border)] space-y-1.5">
                  <div className="font-mono-tech font-semibold text-[var(--accent)] truncate">{cs.sessionId}</div>
                  <div className="text-[var(--ink-muted)]">{cs.agentId} · {cs.projectName || "Unassigned"} · {cs.primaryModel || "Unavailable"}</div>
                  <div className="grid grid-cols-3 gap-2 pt-1 font-mono-tech">
                    <div><span className="text-[var(--ink-faint)] block">Duration</span>{formatDurationMs(cs.durationMs)}</div>
                    <div><span className="text-[var(--ink-faint)] block">Reqs / Tools</span>{cs.modelRequests} / {cs.toolCalls}</div>
                    <div><span className="text-[var(--ink-faint)] block">Tokens</span>{formatTokens(tok)}</div>
                    <div><span className="text-[var(--ink-faint)] block">Input</span>{formatTokens(cs.inputTokens)}</div>
                    <div><span className="text-[var(--ink-faint)] block">Cache Read</span>{formatTokens(cs.cacheReadTokens)}</div>
                    <div><span className="text-[var(--ink-faint)] block">API-Equiv</span>{formatUsd(cs.estimatedUsd)}</div>
                  </div>
                </div>
              );
            })}
          </div>
        </section>
      )}

      <section className="panel-surface overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-[var(--ink-faint)] border-b border-[var(--border)] bg-[var(--surface-raised)]">
                <th className="py-2.5 px-3 font-medium w-8" title="Select 2 sessions to compare">Cmp</th>
                <th className="py-2.5 px-4 font-medium">Session</th>
                <th className="py-2.5 px-3 font-medium">Agent</th>
                <th className="py-2.5 px-3 font-medium">Project</th>
                <th className="py-2.5 px-3 font-medium">Model</th>
                <th className="py-2.5 px-3 font-medium text-right">Duration</th>
                <th className="py-2.5 px-3 font-medium text-right">Reqs / Tools</th>
                <th className="py-2.5 px-3 font-medium text-right">Tokens</th>
                <th className="py-2.5 px-4 font-medium text-right">API-Equiv</th>
              </tr>
            </thead>
            <tbody>
              {items.length === 0 ? (
                <tr>
                  <td colSpan={9} className="py-10 text-center text-sm text-[var(--ink-muted)]">
                    No sessions match the active filters.
                  </td>
                </tr>
              ) : (
                items.map((s) => {
                  const tok =
                    s.inputTokens !== null || s.outputTokens !== null
                      ? (s.inputTokens || 0) + (s.outputTokens || 0) + (s.cacheReadTokens || 0)
                      : null;
                  return (
                    <tr key={s.sessionId} className="border-b border-[var(--border)] last:border-0 hover:bg-[var(--surface-inset)]/60">
                      <td className="py-2.5 px-3">
                        <input
                          type="checkbox"
                          aria-label={`Compare ${s.sessionId}`}
                          checked={compareIds.includes(s.sessionId)}
                          onChange={() => toggleCompare(s.sessionId)}
                          className="accent-[var(--accent)] cursor-pointer"
                        />
                      </td>
                      <td className="py-2.5 px-4">
                        <Link
                          href={linkWithFilters(`/sessions/${encodeURIComponent(s.sessionId)}`)}
                          className="font-mono-tech text-xs font-semibold text-[var(--accent)] hover:underline"
                        >
                          {s.sessionId}
                        </Link>
                        {s.measurement === "simulated" && (
                          <span className="ml-2 pastel-pill pill-butter">sim</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3">{s.agentId}</td>
                      <td className="py-2.5 px-3 text-[var(--ink-muted)]">{s.projectName || "—"}</td>
                      <td className="py-2.5 px-3 font-mono-tech text-xs">{s.primaryModel || "Unavailable"}</td>
                      <td className="py-2.5 px-3 text-right num-tabular text-[var(--ink-muted)]">{formatDurationMs(s.durationMs)}</td>
                      <td className="py-2.5 px-3 text-right num-tabular">
                        {s.modelRequests} / {s.toolCalls}
                        {s.errors > 0 && <span className="ml-1.5 text-[var(--danger)]">({s.errors} err)</span>}
                      </td>
                      <td className="py-2.5 px-3 text-right num-tabular">{formatTokens(tok)}</td>
                      <td className="py-2.5 px-4 text-right num-tabular font-semibold">{formatUsd(s.estimatedUsd)}</td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between px-4 py-3 border-t border-[var(--border)] text-xs text-[var(--ink-muted)]">
          <span>
            Showing {items.length === 0 ? 0 : page * limit + 1}–{page * limit + items.length} of {total}
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
              className="btn-tactile px-2 py-1"
            >
              <ChevronLeft className="w-3.5 h-3.5" />
              Prev
            </button>
            <button
              type="button"
              disabled={(page + 1) * limit >= total}
              onClick={() => setPage((p) => p + 1)}
              className="btn-tactile px-2 py-1"
            >
              Next
              <ChevronRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </section>
    </ShellFrame>
  );
}

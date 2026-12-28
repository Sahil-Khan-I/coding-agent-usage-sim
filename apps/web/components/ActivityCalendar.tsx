"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { formatDurationMs, formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet } from "@/lib/api";

export interface CalendarDay {
  day: string;
  weekday: number;
  tokens: number;
  events: number;
  summaryOnlyTokens: number;
  requests: number;
  toolCalls: number;
  sessions: number;
  durationMs: number;
  estimatedUsd: number;
  pricedRequests: number;
}

interface DayDrilldown {
  day: string;
  summary: { tokens: number; summaryOnlyTokens: number; requests: number; pricedRequests: number; estimatedUsd: number | null; peakHour: number | null };
  agents: Array<{ agentId: string; requests: number; toolCalls: number; tokens: number; summaryOnlyTokens: number; estimatedUsd: number | null }>;
  models: Array<{ model: string; provider: string; requests: number; tokens: number; estimatedUsd: number | null }>;
  projects: Array<{ projectId: string; name: string; requests: number; tokens: number; estimatedUsd: number }>;
  sessions: Array<{
    sessionId: string;
    agentId: string;
    primaryModel: string | null;
    projectName: string | null;
    durationMs: number | null;
    modelRequests: number;
    tokens: number | null;
    estimatedUsd: number | null;
  }>;
}

type CalMetric = "events" | "tokens" | "estimatedUsd" | "requests" | "sessions" | "toolCalls" | "durationMs";

const METRIC_LABELS: Record<CalMetric, string> = {
  events: "Activity",
  tokens: "Tokens",
  estimatedUsd: "API-Equiv $",
  requests: "Requests",
  sessions: "Sessions",
  toolCalls: "Tool Calls",
  durationMs: "Span",
};

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const INTENSITY_STYLES = [
  "var(--cal-0)",
  "var(--cal-1)",
  "var(--cal-2)",
  "var(--cal-3)",
  "var(--cal-4)",
];

export function ActivityCalendar({
  days,
  includeSimulated = false,
}: {
  days: CalendarDay[];
  includeSimulated?: boolean;
}) {
  const [metric, setMetric] = useState<CalMetric>("events");
  const [range, setRange] = useState<"annual" | "monthly" | "weekly">("annual");
  const [weekOffset, setWeekOffset] = useState(0);
  const [selectedDay, setSelectedDay] = useState<string | null>(null);
  const [drilldown, setDrilldown] = useState<DayDrilldown | null>(null);
  const [loadingDay, setLoadingDay] = useState(false);

  const visibleGrid = useMemo(() => {
    const map = new Map(days.map((d) => [d.day, d]));
    const count = range === "weekly" ? 7 : range === "monthly" ? 35 : 365;
    const today = new Date();
    const firstDate = range === "weekly"
      ? new Date(today.getFullYear(), today.getMonth(), today.getDate() - ((today.getDay() + 6) % 7) + weekOffset * 7)
      : new Date(today.getFullYear(), today.getMonth(), today.getDate() - count + 1);
    const firstWeekday = range === "weekly" ? 0 : (firstDate.getDay() + 6) % 7;
    const cells: Array<{ key: string; day?: string; data?: CalendarDay }> = [];
    for (let i = 0; i < firstWeekday; i++) {
      cells.push({ key: `padding-${i}` });
    }
    for (let i = 0; i < count; i++) {
      const dt = new Date(firstDate.getFullYear(), firstDate.getMonth(), firstDate.getDate() + i);
      const iso = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
      cells.push({ key: iso, day: iso, data: map.get(iso) });
    }
    return cells;
  }, [days, range, weekOffset]);

  const maxVal = useMemo(() => {
    let m = 0;
    for (const c of visibleGrid) {
      const v = c.data ? c.data[metric] : 0;
      if (v > m) m = v;
    }
    return m;
  }, [visibleGrid, metric]);

  const openDay = async (day: string) => {
    setSelectedDay(day);
    setLoadingDay(true);
    try {
      const res = await apiGet<DayDrilldown>(`/api/activity/day?day=${encodeURIComponent(day)}&includeSimulated=${includeSimulated}`);
      setDrilldown(res);
    } finally {
      setLoadingDay(false);
    }
  };

  const levelFor = (val: number) => {
    if (val <= 0 || maxVal <= 0) return 0;
    const ratio = Math.log1p(val) / Math.log1p(maxVal);
    if (ratio < 0.25) return 1;
    if (ratio < 0.5) return 2;
    if (ratio < 0.75) return 3;
    return 4;
  };

  const fmtMetric = (v: number) => {
    if (metric === "tokens") return formatTokens(v);
    if (metric === "estimatedUsd") return formatUsd(v);
    if (metric === "durationMs") return formatDurationMs(v);
    return v.toLocaleString();
  };
  const activeDays = visibleGrid.filter((cell) => cell.data && cell.data.events > 0).length;
  const weeklyTotal = visibleGrid.reduce((sum, cell) => sum + (cell.data?.[metric] || 0), 0);

  return (
    <div className="panel-surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
        <div>
          <h2 className="text-base font-semibold">Activity Calendar</h2>
          <p className="text-xs text-[var(--ink-muted)]">Daily colors are log-scaled so lighter activity stays visible. Tokens are only available for some sources; click a day for details.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex p-0.5 rounded-lg border border-[var(--border)] bg-[var(--surface-inset)] text-[11px]">
            {(["annual", "monthly", "weekly"] as const).map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => setRange(r)}
                className={`px-2 py-1 rounded-md capitalize cursor-pointer ${
                  range === r ? "bg-[var(--surface)] font-medium text-[var(--ink)]" : "text-[var(--ink-muted)]"
                }`}
              >
                {r}
              </button>
            ))}
          </div>
          <select
            aria-label="Calendar metric"
            value={metric}
            onChange={(e) => setMetric(e.target.value as CalMetric)}
            className="text-xs px-2 py-1 rounded-md border border-[var(--border)] bg-[var(--surface)]"
          >
            {(Object.keys(METRIC_LABELS) as CalMetric[]).map((k) => (
              <option key={k} value={k}>{METRIC_LABELS[k]}</option>
            ))}
          </select>
        </div>
      </div>

      {range === "weekly" && (
        <div className="flex items-center justify-between gap-2 mb-2 text-xs">
          <button
            type="button"
            onClick={() => setWeekOffset((offset) => offset - 1)}
            aria-label="Previous week"
            className="btn-tactile px-2 py-1"
          >
            <ChevronLeft className="w-3.5 h-3.5" />
            Previous
          </button>
          <span className="text-[var(--ink-muted)]">
            {visibleGrid[0]?.day} – {visibleGrid[visibleGrid.length - 1]?.day}
          </span>
          <button
            type="button"
            onClick={() => setWeekOffset((offset) => Math.min(0, offset + 1))}
            disabled={weekOffset === 0}
            aria-label="Next week"
            className="btn-tactile px-2 py-1"
          >
            Next
            <ChevronRight className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      <div className="overflow-x-auto pb-1">
        <div
          className={`grid gap-1 ${
            range === "weekly"
              ? "grid-cols-7 min-w-[560px] gap-2"
              : range === "monthly"
                ? "grid-cols-7 max-w-md"
                : "grid-flow-col grid-rows-7 w-max"
          }`}
          role="grid"
          aria-label={range === "weekly" ? "Weekly activity by day" : "Daily activity calendar"}
        >
          {visibleGrid.map((cell) => {
            const day = cell.day;
            if (!day) {
              return <span key={cell.key} aria-hidden="true" className="w-3.5 h-3.5 sm:w-4 sm:h-4" />;
            }
            const val = cell.data ? cell.data[metric] : 0;
            const lvl = levelFor(val);
            const active = selectedDay === day;
            const weekday = cell.data?.weekday ?? (new Date(`${day}T12:00:00`).getDay() + 6) % 7;
            return (
              <button
                key={cell.key}
                type="button"
                onClick={() => openDay(day)}
                title={`${day}: ${fmtMetric(val)} ${METRIC_LABELS[metric]}`}
                aria-label={`${day}, ${fmtMetric(val)} ${METRIC_LABELS[metric]}`}
                style={range === "weekly" ? undefined : { backgroundColor: INTENSITY_STYLES[lvl] }}
                className={`${
                  range === "weekly"
                    ? "flex flex-col items-center justify-center gap-1.5 p-2 rounded-lg border bg-[var(--surface)] hover:bg-[var(--surface-inset)]"
                    : "w-3.5 h-3.5 sm:w-4 sm:h-4 rounded-[3px] border hover:scale-125"
                } transition-transform cursor-pointer ${
                  active ? "border-[var(--ink)] ring-1 ring-[var(--ink)]" : "border-[var(--border)]/50"
                }`}
              >
                {range === "weekly" ? (
                  <>
                    <span className="text-[10px] font-medium text-[var(--ink-muted)]">{WEEKDAYS[weekday]}</span>
                    <span className="text-[10px] text-[var(--ink-faint)]">{day.slice(5)}</span>
                    <span
                      className="w-8 h-8 rounded-md"
                      style={{ backgroundColor: INTENSITY_STYLES[lvl] }}
                      aria-hidden="true"
                    />
                    <span className="text-[10px] num-tabular text-[var(--ink-muted)]">{fmtMetric(val)}</span>
                  </>
                ) : null}
              </button>
            );
          })}
        </div>
      </div>

      <div className="flex items-center justify-between text-[11px] text-[var(--ink-faint)] mt-2">
        <span>
          {range === "weekly" && `${activeDays}/7 active days · ${fmtMetric(weeklyTotal)} ${METRIC_LABELS[metric]} · `}
          {visibleGrid.find((cell) => cell.day)?.day} → {visibleGrid.slice().reverse().find((cell) => cell.day)?.day}
        </span>
        <div className="flex items-center gap-1">
          <span>Less</span>
          {INTENSITY_STYLES.map((bg, i) => (
            <span key={i} className="w-3 h-3 rounded-[2px]" style={{ backgroundColor: bg }} />
          ))}
          <span>More</span>
        </div>
      </div>

      {selectedDay && (
        <div className="fixed inset-0 z-50 flex justify-end bg-black/25 backdrop-blur-[1px]" role="dialog" aria-modal="true" aria-label={`Activity for ${selectedDay}`}>
          <button type="button" className="flex-1 cursor-default" onClick={() => setSelectedDay(null)} aria-label="Close backdrop" />
          <aside className="w-full max-w-md bg-[var(--surface)] border-l border-[var(--border)] h-full overflow-y-auto p-5 shadow-[var(--shadow-popover)]">
            <div className="flex items-center justify-between pb-3 border-b border-[var(--border)]">
              <div>
                <div className="text-[11px] uppercase tracking-wider text-[var(--ink-faint)]">Day Activity</div>
                <h3 className="text-xl font-editorial font-semibold">{selectedDay}</h3>
              </div>
              <button type="button" onClick={() => setSelectedDay(null)} className="btn-tactile px-2 py-1.5" aria-label="Close day drawer">
                <X className="w-4 h-4" />
              </button>
            </div>
            {loadingDay ? (
              <div className="py-10 text-xs text-[var(--ink-muted)]">Loading day telemetry...</div>
            ) : drilldown ? (
              <div className="mt-4 space-y-5 text-xs">
                <div className="grid grid-cols-2 gap-2">
                  <div className="panel-subtle p-3">
                    <div className="text-[10px] uppercase text-[var(--ink-faint)]">Tokens</div>
                    <div className="text-lg font-semibold num-tabular">{formatTokens(drilldown.summary.tokens)}</div>
                    {drilldown.summary.summaryOnlyTokens > 0 && (
                      <div className="text-[10px] text-[var(--ink-muted)]">
                        {formatTokens(drilldown.summary.summaryOnlyTokens)} session summary-only
                      </div>
                    )}
                  </div>
                  <div className="panel-subtle p-3">
                    <div className="text-[10px] uppercase text-[var(--ink-faint)]">API-Equivalent</div>
                    <div className="text-lg font-semibold num-tabular">
                      {drilldown.summary.estimatedUsd == null ? "Unpriced" : formatUsd(drilldown.summary.estimatedUsd)}
                    </div>
                  </div>
                  <div className="panel-subtle p-3">
                    <div className="text-[10px] uppercase text-[var(--ink-faint)]">Requests</div>
                    <div className="text-lg font-semibold num-tabular">{drilldown.summary.requests.toLocaleString()}</div>
                  </div>
                  <div className="panel-subtle p-3">
                    <div className="text-[10px] uppercase text-[var(--ink-faint)]">Peak Hour</div>
                    <div className="text-lg font-semibold num-tabular">
                      {drilldown.summary.peakHour == null ? "—" : `${String(drilldown.summary.peakHour).padStart(2, "0")}:00`}
                    </div>
                  </div>
                </div>

                {drilldown.agents.length > 0 && (
                  <div>
                    <div className="font-semibold uppercase text-[10px] tracking-wider text-[var(--ink-faint)] mb-1.5">Agents</div>
                    <div className="space-y-1.5">
                      {drilldown.agents.map((a) => (
                        <div key={a.agentId} className="flex justify-between py-1 border-b border-[var(--border)]/60">
                          <span className="font-mono-tech font-medium">{a.agentId}</span>
                          <span className="num-tabular text-[var(--ink-muted)]">
                            {formatTokens(a.tokens)} tokens · {a.requests.toLocaleString()} reqs
                            {" · "}{a.estimatedUsd == null ? "Unpriced" : formatUsd(a.estimatedUsd)}
                            {a.summaryOnlyTokens > 0 ? ` · ${formatTokens(a.summaryOnlyTokens)} summary-only` : ""}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {drilldown.models.length > 0 && (
                  <div>
                    <div className="font-semibold uppercase text-[10px] tracking-wider text-[var(--ink-faint)] mb-1.5">Models</div>
                    <div className="space-y-1.5">
                      {drilldown.models.map((m) => (
                        <div key={m.model} className="flex justify-between py-1 border-b border-[var(--border)]/60">
                          <span className="font-mono-tech">{m.model}</span>
                          <span className="num-tabular text-[var(--ink-muted)]">
                            {formatTokens(m.tokens)} · {m.estimatedUsd == null ? "Unpriced" : formatUsd(m.estimatedUsd)}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {drilldown.sessions.length > 0 && (
                  <div>
                    <div className="font-semibold uppercase text-[10px] tracking-wider text-[var(--ink-faint)] mb-1.5">Sessions</div>
                    <div className="space-y-1.5">
                      {drilldown.sessions.map((s) => (
                        <Link
                          key={s.sessionId}
                          href={`/sessions/${encodeURIComponent(s.sessionId)}`}
                          className="block p-2 rounded-lg border border-[var(--border)] hover:bg-[var(--surface-inset)]"
                        >
                          <div className="flex justify-between">
                            <span className="font-mono-tech font-medium truncate">{s.agentId} · {s.primaryModel || "unknown"}</span>
                            <span className="num-tabular">{s.estimatedUsd == null ? "Unpriced" : formatUsd(s.estimatedUsd)}</span>
                          </div>
                          <div className="text-[11px] text-[var(--ink-faint)]">{s.projectName || "No project"} · {formatDurationMs(s.durationMs)}</div>
                        </Link>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : null}
          </aside>
        </div>
      )}
    </div>
  );
}

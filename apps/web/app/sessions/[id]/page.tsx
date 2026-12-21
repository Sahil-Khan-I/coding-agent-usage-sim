"use client";

import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import { AlertCircle, Flame, ZoomIn, ZoomOut } from "lucide-react";
import { formatDurationMs, formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet } from "@/lib/api";
import { ShellFrame } from "@/components/ShellFrame";
import { EChart } from "@/components/EChart";

interface TimelineEvent {
  id: string;
  agentId: string;
  provider: string | null;
  model: string | null;
  sessionId: string;
  parentSessionId: string | null;
  timestamp: string;
  durationMs: number | null;
  eventType: string;
  tokens: {
    input: number | null;
    output: number | null;
    cacheRead: number | null;
    cacheWrite: number | null;
    reasoning: number | null;
  };
  cost: {
    actualUsd: number | null;
    estimatedUsd: number | null;
    pricingVersion: string | null;
  };
  cumulativeTokens: number;
  cumulativeEstimatedUsd: number;
  status: string | null;
  sourceRecordId: string;
  sourceSchemaVersion: string | null;
  measurement: string;
  metadata: Record<string, unknown>;
}

interface TimelineResponse {
  session: {
    sessionId: string;
    agentId: string;
    projectName: string | null;
    startedAt: string | null;
    endedAt: string | null;
    durationMs: number | null;
    primaryModel: string | null;
    measurement: string;
    eventCount: number;
    modelRequests: number;
    toolCalls: number;
    errors: number;
    estimatedUsd: number | null;
  };
  childSessions: Array<{ session_id: string }>;
  costSpikeEventId: string | null;
  events: TimelineEvent[];
}

const LANE_COLOR: Record<string, string> = {
  model_request: "var(--sage)",
  file_read: "var(--sky)",
  file_write: "var(--peach)",
  command: "var(--butter)",
  tool_call: "var(--lavender)",
  error: "var(--danger-bg)",
  context_compaction: "var(--peach)",
  session_start: "var(--surface-inset)",
};

export default function SessionInspectorPage() {
  const params = useParams<{ id: string }>();
  const sessionId = decodeURIComponent(params.id);
  const [data, setData] = useState<TimelineResponse | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [zoomRange, setZoomRange] = useState<[number, number]>([0, 100]);

  useEffect(() => {
    apiGet<TimelineResponse>(`/api/sessions/${encodeURIComponent(sessionId)}`).then((res) => {
      setData(res);
      setSelectedId(res.costSpikeEventId || res.events[0]?.id || null);
    });
  }, [sessionId]);

  const filteredEvents = useMemo(() => {
    if (!data) return [];
    const base = typeFilter === "all" ? data.events : data.events.filter((e) => e.eventType === typeFilter);
    const lo = Math.floor((zoomRange[0] / 100) * base.length);
    const hi = Math.max(lo + 1, Math.ceil((zoomRange[1] / 100) * base.length));
    return base.slice(lo, hi);
  }, [data, typeFilter, zoomRange]);

  const selectedEvent = useMemo(
    () => data?.events.find((e) => e.id === selectedId) || null,
    [data, selectedId]
  );

  const curveOption = useMemo<EChartsOption>(() => {
    const evs = filteredEvents;
    return {
      tooltip: { trigger: "axis" },
      grid: { left: 62, right: 62, top: 30, bottom: 26 },
      xAxis: { type: "category", data: evs.map((_, i) => `#${i + 1}`), axisLabel: { color: "#666c65", fontSize: 10 } },
      yAxis: [
        {
          type: "value",
          name: "Tokens",
          splitLine: { lineStyle: { color: "#e0e3dc", type: "dashed" } },
          axisLabel: { color: "#666c65", fontSize: 10, formatter: (v: number) => (v >= 1000 ? `${Math.round(v / 1000)}K` : `${v}`) },
        },
        {
          type: "value",
          name: "USD",
          axisLabel: { color: "#666c65", fontSize: 10, formatter: "${value}" },
        },
      ],
      series: [
        {
          name: "Cumulative tokens",
          type: "line",
          smooth: true,
          showSymbol: false,
          data: evs.map((e) => e.cumulativeTokens),
          itemStyle: { color: "#2c5e3f" },
          areaStyle: { color: "rgba(44,94,63,0.12)" },
        },
        {
          name: "Cumulative API-equiv USD",
          type: "line",
          yAxisIndex: 1,
          smooth: true,
          showSymbol: false,
          data: evs.map((e) => e.cumulativeEstimatedUsd),
          itemStyle: { color: "#c98b5b" },
        },
      ],
    };
  }, [filteredEvents]);

  if (!data) {
    return (
      <ShellFrame>
        <div className="p-8 text-sm text-[var(--ink-muted)]">Loading session profiler...</div>
      </ShellFrame>
    );
  }

  const s = data.session;
  const eventTypes = Array.from(new Set(data.events.map((e) => e.eventType)));

  return (
    <ShellFrame>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <span className="pastel-pill pill-sage">{s.agentId}</span>
            {s.measurement === "simulated" && <span className="pastel-pill pill-butter">Simulated</span>}
            {data.childSessions.length > 0 && (
              <span className="pastel-pill pill-lavender">{data.childSessions.length} subagent lane(s)</span>
            )}
          </div>
          <h1 className="text-xl font-semibold font-mono-tech mt-2">{s.sessionId}</h1>
          <p className="text-xs text-[var(--ink-muted)] mt-1">
            Project: {s.projectName || "Unassigned"} · Model: {s.primaryModel || "Unavailable"} · Duration:{" "}
            {formatDurationMs(s.durationMs)} · API-equivalent: {formatUsd(s.estimatedUsd)}
          </p>
        </div>

        {data.costSpikeEventId && (
          <button
            type="button"
            onClick={() => setSelectedId(data.costSpikeEventId)}
            className="btn-tactile"
          >
            <Flame className="w-4 h-4 text-[#b45309]" />
            Jump to Costliest Turn
          </button>
        )}
      </div>

      {/* Cumulative Token & Cost Curve */}
      <section className="panel-surface p-4 mb-5">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
          <div className="text-xs font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
            Cumulative Token &amp; Cost Trajectory
          </div>
          <div className="flex items-center gap-2 text-xs">
            <select
              value={typeFilter}
              onChange={(e) => setTypeFilter(e.target.value)}
              className="px-2 py-1 rounded border border-[var(--border)] bg-[var(--surface)]"
            >
              <option value="all">All event types ({data.events.length})</option>
              {eventTypes.map((et) => (
                <option key={et} value={et}>
                  {et}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => setZoomRange(([a, b]) => [Math.min(b - 10, a + 10), Math.max(a + 10, b - 10)])}
              className="btn-tactile px-2 py-1"
              title="Zoom in timeline"
            >
              <ZoomIn className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setZoomRange([0, 100])}
              className="btn-tactile px-2 py-1"
              title="Reset zoom"
            >
              <ZoomOut className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
        <EChart option={curveOption} height={190} />
      </section>

      {/* Profiler Timeline + Side Inspector */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <section className="lg:col-span-8 panel-surface overflow-hidden">
          <div className="px-4 py-2.5 border-b border-[var(--border)] bg-[var(--surface-raised)] text-xs font-semibold text-[var(--ink-muted)] flex justify-between">
            <span>Execution Timeline ({filteredEvents.length} events shown)</span>
            <span>Measured duration shown only when recorded</span>
          </div>
          <div className="max-h-[520px] overflow-y-auto divide-y divide-[var(--border)]">
            {filteredEvents.map((ev, idx) => {
              const isSelected = ev.id === selectedId;
              const isSpike = ev.id === data.costSpikeEventId;
              const isChild = Boolean(ev.parentSessionId);
              const tokSum = (ev.tokens.input || 0) + (ev.tokens.output || 0) + (ev.tokens.cacheRead || 0);
              return (
                <button
                  key={ev.id}
                  type="button"
                  onClick={() => setSelectedId(ev.id)}
                  className={`w-full text-left px-4 py-2.5 flex items-center justify-between gap-3 transition-colors cursor-pointer ${
                    isSelected ? "bg-[var(--surface-inset)]" : "hover:bg-[var(--surface-inset)]/50"
                  } ${isChild ? "pl-9 border-l-2 border-l-[var(--lavender-ink)]" : ""}`}
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className="font-mono-tech text-[11px] text-[var(--ink-faint)] w-7 shrink-0">#{idx + 1}</span>
                    <span
                      className="px-2 py-0.5 rounded text-[11px] font-medium shrink-0"
                      style={{ background: LANE_COLOR[ev.eventType] || "var(--surface-inset)" }}
                    >
                      {ev.eventType}
                    </span>
                    <span className="text-xs truncate font-medium">
                      {String(ev.metadata.toolName || ev.model || ev.status || ev.sourceRecordId)}
                    </span>
                    {isSpike && (
                      <span className="pastel-pill pill-peach shrink-0">
                        <Flame className="w-3 h-3" /> Peak cost
                      </span>
                    )}
                    {ev.eventType === "error" && <AlertCircle className="w-3.5 h-3.5 text-[var(--danger)] shrink-0" />}
                  </div>
                  <div className="flex items-center gap-4 shrink-0 font-mono-tech text-[11px] text-[var(--ink-muted)]">
                    <span>{ev.durationMs !== null ? formatDurationMs(ev.durationMs) : "—"}</span>
                    <span>{tokSum > 0 ? formatTokens(tokSum) : "—"}</span>
                    <span className="w-16 text-right font-semibold text-[var(--ink)]">
                      {ev.cost.estimatedUsd ? formatUsd(ev.cost.estimatedUsd) : "—"}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </section>

        <aside className="lg:col-span-4 panel-surface p-4 h-fit sticky top-20">
          <div className="text-xs font-semibold uppercase tracking-wider text-[var(--ink-muted)] mb-3">
            Event Inspector
          </div>
          {!selectedEvent ? (
            <div className="text-xs text-[var(--ink-muted)]">Select a timeline event to inspect details.</div>
          ) : (
            <div className="space-y-4 text-xs">
              <div>
                <div className="font-semibold text-sm">{selectedEvent.eventType}</div>
                <div className="font-mono-tech text-[var(--ink-muted)] mt-0.5">{selectedEvent.timestamp}</div>
              </div>

              <div className="grid grid-cols-2 gap-2 p-3 rounded-lg bg-[var(--surface-inset)]">
                <div>
                  <div className="text-[var(--ink-faint)]">Model</div>
                  <div className="font-mono-tech font-medium mt-0.5">{selectedEvent.model || "Unavailable"}</div>
                </div>
                <div>
                  <div className="text-[var(--ink-faint)]">Measured Duration</div>
                  <div className="font-mono-tech font-medium mt-0.5">{formatDurationMs(selectedEvent.durationMs)}</div>
                </div>
                <div>
                  <div className="text-[var(--ink-faint)]">Measurement</div>
                  <div className="font-medium mt-0.5 capitalize">{selectedEvent.measurement}</div>
                </div>
                <div>
                  <div className="text-[var(--ink-faint)]">Pricing Version</div>
                  <div className="font-mono-tech mt-0.5">{selectedEvent.cost.pricingVersion || "Unavailable"}</div>
                </div>
              </div>

              <div>
                <div className="font-semibold mb-1.5">Token Breakdown</div>
                <div className="space-y-1 font-mono-tech">
                  <div className="flex justify-between"><span>Uncached input</span><span>{formatTokens(selectedEvent.tokens.input)}</span></div>
                  <div className="flex justify-between"><span>Output</span><span>{formatTokens(selectedEvent.tokens.output)}</span></div>
                  <div className="flex justify-between"><span>Cache read</span><span>{formatTokens(selectedEvent.tokens.cacheRead)}</span></div>
                  <div className="flex justify-between"><span>Cache write</span><span>{formatTokens(selectedEvent.tokens.cacheWrite)}</span></div>
                  <div className="flex justify-between"><span>Reasoning</span><span>{formatTokens(selectedEvent.tokens.reasoning)}</span></div>
                </div>
              </div>

              <div>
                <div className="font-semibold mb-1.5">Provenance &amp; Metadata</div>
                <pre className="p-2.5 rounded-lg bg-[var(--surface-inset)] overflow-x-auto text-[11px] font-mono-tech">
                  {JSON.stringify(
                    {
                      sourceRecordId: selectedEvent.sourceRecordId,
                      schemaVersion: selectedEvent.sourceSchemaVersion,
                      ...selectedEvent.metadata,
                    },
                    null,
                    2
                  )}
                </pre>
              </div>
            </div>
          )}
        </aside>
      </div>
    </ShellFrame>
  );
}

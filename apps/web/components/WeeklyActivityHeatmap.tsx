"use client";

import { useMemo, useState } from "react";
import { formatTokens, formatUsd } from "@agentscope/analytics";

export interface DayHourHeatmapCell {
  weekday: number;
  hour: number;
  requests: number;
  tokens: number;
  estimatedUsd: number;
}

type HeatmapMetric = "requests" | "tokens" | "estimatedUsd";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const HOURS = Array.from({ length: 24 }, (_, hour) => hour);
const INTENSITY_STYLES = [
  "var(--cal-0)",
  "var(--cal-1)",
  "var(--cal-2)",
  "var(--cal-3)",
  "var(--cal-4)",
];
const METRICS: Array<{ value: HeatmapMetric; label: string }> = [
  { value: "requests", label: "Requests" },
  { value: "tokens", label: "Tokens" },
  { value: "estimatedUsd", label: "API-Equiv $" },
];

export function WeeklyActivityHeatmap({ data }: { data: DayHourHeatmapCell[] }) {
  const [metric, setMetric] = useState<HeatmapMetric>("requests");
  const values = useMemo(
    () => new Map(data.map((cell) => [`${cell.weekday}:${cell.hour}`, cell[metric]])),
    [data, metric],
  );
  const maxValue = useMemo(() => Math.max(0, ...values.values()), [values]);
  const metricLabel = METRICS.find((option) => option.value === metric)?.label || "Activity";
  const formatValue = (value: number) => {
    if (metric === "tokens") return formatTokens(value);
    if (metric === "estimatedUsd") return formatUsd(value);
    return value.toLocaleString();
  };
  const intensityFor = (value: number) => {
    if (value <= 0 || maxValue <= 0) return 0;
    const ratio = Math.log1p(value) / Math.log1p(maxValue);
    if (ratio < 0.25) return 1;
    if (ratio < 0.5) return 2;
    if (ratio < 0.75) return 3;
    return 4;
  };

  return (
    <section className="panel-surface p-5">
      <div className="flex items-start justify-between gap-3 mb-4">
        <div>
          <h2 className="text-base font-semibold">Weekly Activity Heatmap</h2>
          <p className="text-xs text-[var(--ink-muted)] mt-0.5">
            Activity by weekday and local hour across the selected range.
          </p>
        </div>
        <select
          aria-label="Weekly heatmap metric"
          value={metric}
          onChange={(event) => {
            const next = METRICS.find((option) => option.value === event.currentTarget.value);
            if (next) setMetric(next.value);
          }}
          className="text-xs px-2 py-1 rounded-md border border-[var(--border)] bg-[var(--surface)] shrink-0"
        >
          {METRICS.map((option) => (
            <option key={option.value} value={option.value}>{option.label}</option>
          ))}
        </select>
      </div>

      <div className="overflow-x-auto pb-2">
        <div
          role="grid"
          aria-label="Activity by weekday and hour"
          className="grid gap-1 min-w-[490px]"
          style={{ gridTemplateColumns: "2.5rem repeat(24, minmax(12px, 1fr))" }}
        >
          <div role="row" className="contents">
            <span role="columnheader" aria-label="Weekday" />
            {HOURS.map((hour) => (
              <span
                key={`hour-${hour}`}
                role="columnheader"
                className="text-center text-[9px] leading-4 text-[var(--ink-faint)]"
              >
                {hour % 6 === 0 ? String(hour).padStart(2, "0") : ""}
              </span>
            ))}
          </div>
          {WEEKDAYS.map((weekday, weekdayIndex) => (
            <div key={weekday} role="row" className="contents">
              <span
                role="rowheader"
                className="text-[10px] leading-4 text-[var(--ink-muted)] self-center"
              >
                {weekday}
              </span>
              {HOURS.map((hour) => {
                const value = values.get(`${weekdayIndex}:${hour}`) || 0;
                return (
                  <button
                    key={`${weekday}-${hour}`}
                    type="button"
                    role="gridcell"
                    title={`${weekday} ${String(hour).padStart(2, "0")}:00 · ${formatValue(value)} ${metricLabel}`}
                    aria-label={`${weekday}, ${String(hour).padStart(2, "0")}:00, ${formatValue(value)} ${metricLabel}`}
                    style={{ backgroundColor: INTENSITY_STYLES[intensityFor(value)] }}
                    className="aspect-square min-w-0 rounded-[3px] border border-[var(--border)]/40 transition-transform hover:scale-125 focus-visible:z-10"
                  />
                );
              })}
            </div>
          ))}
        </div>
      </div>

      <div className="flex items-center justify-between gap-3 text-[10px] text-[var(--ink-faint)]">
        <span>Log-scaled so lighter activity remains visible</span>
        <div className="flex items-center gap-1 shrink-0">
          <span>Less</span>
          {INTENSITY_STYLES.map((background, index) => (
            <span
              key={index}
              className="w-3 h-3 rounded-[2px]"
              style={{ backgroundColor: background }}
              aria-hidden="true"
            />
          ))}
          <span>More</span>
        </div>
      </div>
    </section>
  );
}

"use client";

import { useState } from "react";
import { Check, Copy, X } from "lucide-react";
import { formatTokens, formatUsd } from "@agentscope/analytics";

export interface CostMicroscopeData {
  title: string;
  subtitle?: string;
  agentId?: string | null;
  model?: string | null;
  inputTokens?: number | null;
  cacheReadTokens?: number | null;
  cacheWriteTokens?: number | null;
  outputTokens?: number | null;
  reasoningTokens?: number | null;
  summaryOnlyTokens?: number | null;
  estimatedUsd?: number | null;
  pricingVersion?: string | null;
  pricingConfidence?: string | null;
  effectiveDate?: string | null;
  rates?: {
    inputPer1m?: number;
    cacheReadPer1m?: number;
    cacheWritePer1m?: number;
    outputPer1m?: number;
  };
  formula?: string | null;
  limitations?: string | null;
  recordsCount?: number | null;
}

export function CostMicroscope({
  data,
  onClose,
}: {
  data: CostMicroscopeData | null;
  onClose: () => void;
}) {
  const [copiedMode, setCopiedMode] = useState<"md" | "json" | null>(null);
  if (!data) return null;

  const md = [
    `### Cost Audit: ${data.title}`,
    data.subtitle ? `- Context: ${data.subtitle}` : null,
    data.agentId ? `- Agent: \`${data.agentId}\`` : null,
    data.model ? `- Model: \`${data.model}\`` : null,
    `- Uncached Input: ${formatTokens(data.inputTokens ?? null)}`,
    `- Cache Read: ${formatTokens(data.cacheReadTokens ?? null)}`,
    `- Cache Write: ${formatTokens(data.cacheWriteTokens ?? null)}`,
    `- Output: ${formatTokens(data.outputTokens ?? null)}`,
    `- Reasoning: ${formatTokens(data.reasoningTokens ?? null)}`,
    data.summaryOnlyTokens != null ? `- Session summary-only tokens (no input/output split): ${formatTokens(data.summaryOnlyTokens)}` : null,
    `- Estimated API-Equivalent: ${data.estimatedUsd == null ? "Unavailable (unpriced)" : formatUsd(data.estimatedUsd)}`,
    data.pricingVersion ? `- Pricing Version: \`${data.pricingVersion}\`` : null,
    data.pricingConfidence ? `- Pricing Confidence: \`${data.pricingConfidence}\`` : null,
    data.formula ? `- Formula: \`${data.formula}\`` : null,
  ]
    .filter(Boolean)
    .join("\n");

  const copy = async (mode: "md" | "json") => {
    try {
      await navigator.clipboard.writeText(mode === "md" ? md : JSON.stringify(data, null, 2));
      setCopiedMode(mode);
      setTimeout(() => setCopiedMode(null), 1600);
    } catch {
      // ignore clipboard errors in headless mode
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/25 backdrop-blur-[1px]" role="dialog" aria-modal="true" aria-label="Cost Microscope">
      <button type="button" className="flex-1 cursor-default" onClick={onClose} aria-label="Close backdrop" />
      <aside className="w-full max-w-md bg-[var(--surface)] border-l border-[var(--border)] h-full overflow-y-auto p-5 shadow-[var(--shadow-popover)] flex flex-col">
        <div className="flex items-start justify-between gap-3 pb-4 border-b border-[var(--border)]">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[var(--ink-faint)]">Cost Microscope</div>
            <h2 className="text-lg font-semibold mt-0.5">{data.title}</h2>
            {data.subtitle && <p className="text-xs text-[var(--ink-muted)] mt-0.5">{data.subtitle}</p>}
          </div>
          <button type="button" onClick={onClose} className="btn-tactile px-2 py-1.5" aria-label="Close Cost Microscope">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="mt-4 p-4 rounded-lg bg-[var(--surface-inset)] border border-[var(--border)]">
          <div className="text-[11px] uppercase tracking-wider text-[var(--ink-faint)]">Estimated API-Equivalent</div>
          <div className="text-3xl font-editorial font-semibold num-tabular mt-1">
            {data.estimatedUsd == null ? "Unavailable" : formatUsd(data.estimatedUsd)}
          </div>
          <div className="flex flex-wrap gap-1.5 mt-2">
            {data.pricingConfidence && (
              <span className={`pastel-pill ${data.pricingConfidence === "unavailable" ? "pill-peach" : "pill-mint"}`}>
                {data.pricingConfidence}
              </span>
            )}
            {data.pricingVersion && <span className="pastel-pill pill-sky">v{data.pricingVersion}</span>}
            {data.recordsCount != null && <span className="pastel-pill pill-sage">{data.recordsCount.toLocaleString()} records</span>}
          </div>
        </div>

        <div className="mt-5 space-y-2 text-xs">
          <div className="font-semibold text-[var(--ink)] uppercase tracking-wider text-[11px]">Token Breakdown</div>
          {[
            ["Uncached Input", data.inputTokens],
            ["Cached Input Read", data.cacheReadTokens],
            ["Cache Creation", data.cacheWriteTokens],
            ["Output Generation", data.outputTokens],
            ["Reasoning (subset where inclusive)", data.reasoningTokens],
          ].map(([lbl, val]) => (
            <div key={String(lbl)} className="flex justify-between py-1.5 border-b border-[var(--border)]/70">
              <span className="text-[var(--ink-muted)]">{String(lbl)}</span>
              <span className="font-mono-tech font-medium">{formatTokens((val as number | null) ?? null)}</span>
            </div>
          ))}
          {data.summaryOnlyTokens != null && (
            <div className="flex justify-between py-1.5 border-b border-[var(--border)]/70">
              <span className="text-[var(--ink-muted)]">Session summary-only (no input/output split)</span>
              <span className="font-mono-tech font-medium">{formatTokens(data.summaryOnlyTokens)}</span>
            </div>
          )}
        </div>

        {data.rates && (
          <div className="mt-5 space-y-1.5 text-xs">
            <div className="font-semibold text-[var(--ink)] uppercase tracking-wider text-[11px]">Applied Unit Rates ($ / 1M tokens)</div>
            <div className="grid grid-cols-2 gap-2">
              {Object.entries({
                Input: data.rates.inputPer1m,
                "Cache Read": data.rates.cacheReadPer1m,
                "Cache Write": data.rates.cacheWritePer1m,
                Output: data.rates.outputPer1m,
              }).map(([k, v]) => (
                <div key={k} className="panel-subtle p-2">
                  <div className="text-[10px] text-[var(--ink-faint)] uppercase">{k}</div>
                  <div className="font-mono-tech font-semibold">{v == null ? "—" : `$${v.toFixed(3)}`}</div>
                </div>
              ))}
            </div>
          </div>
        )}

        {data.formula && (
          <div className="mt-5">
            <div className="font-semibold text-[var(--ink)] uppercase tracking-wider text-[11px] mb-1.5">Formula</div>
            <pre className="p-3 rounded-lg bg-[var(--surface-inset)] border border-[var(--border)] text-[11px] font-mono-tech whitespace-pre-wrap break-words">
              {data.formula}
            </pre>
          </div>
        )}

        <p className="mt-4 text-[11px] leading-relaxed text-[var(--ink-muted)]">
          {data.limitations ||
            "API-equivalent cost reflects public list rates applied to observed tokens. It is never merged with subscription fees, local inference costs, or actual billed API invoices. Unknown models remain null rather than falling back silently."}
        </p>

        <div className="mt-auto pt-5 flex gap-2">
          <button type="button" onClick={() => copy("md")} className="btn-tactile flex-1">
            {copiedMode === "md" ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
            {copiedMode === "md" ? "Copied Markdown" : "Copy Markdown"}
          </button>
          <button type="button" onClick={() => copy("json")} className="btn-tactile flex-1">
            {copiedMode === "json" ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
            {copiedMode === "json" ? "Copied JSON" : "Copy JSON"}
          </button>
        </div>
      </aside>
    </div>
  );
}

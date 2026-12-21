"use client";

import { useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight, Copy, Check, ArrowUpDown } from "lucide-react";
import { formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet, buildFilterQueryString } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";

interface CostCalcMeta {
  unroundedUsd?: string | null;
  pricingVersion?: string;
  pricingConfidence?: string;
  billingMode?: string;
  matchedModelId?: string | null;
  provider?: string;
  effectiveDateUsed?: string | null;
  officialSourceUrl?: string | null;
  formula?: string;
  ratesPer1M?: Record<string, string>;
  tokensUsed?: Record<string, number>;
}

interface CostEventRow {
  id: string;
  timestamp: string;
  agentId: string;
  provider: string | null;
  model: string | null;
  sessionId: string;
  projectName: string | null;
  inputTokens: number | null;
  outputTokens: number | null;
  cacheReadTokens: number | null;
  cacheWriteTokens: number | null;
  reasoningTokens: number | null;
  actualUsd: number | null;
  estimatedUsd: number | null;
  pricingVersion: string | null;
  pricingConfidence: string;
  billingMode: string;
  costCalculation: CostCalcMeta | null;
  sourceRecordId: string;
}

export default function CostExplorerPage() {
  const { filters } = useGlobalFilters();
  const [items, setItems] = useState<CostEventRow[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [confidenceFilter, setConfidenceFilter] = useState("");
  const [billingFilter, setBillingFilter] = useState("");
  const [tokenCat, setTokenCat] = useState("");
  const [sortBy, setSortBy] = useState("estimated_usd");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const limit = 30;

  const load = useCallback(async () => {
    const baseQs = buildFilterQueryString(filters).replace(/^\?/, "");
    const sp = new URLSearchParams(baseQs);
    sp.set("limit", String(limit));
    sp.set("offset", String(page * limit));
    sp.set("sortBy", sortBy);
    sp.set("sortDir", sortDir);
    if (confidenceFilter) sp.set("pricingConfidence", confidenceFilter);
    if (billingFilter) sp.set("billingMode", billingFilter);
    if (tokenCat) sp.set("tokenCategory", tokenCat);
    const res = await apiGet<{ total: number; items: CostEventRow[] }>(`/api/costs/explorer?${sp.toString()}`);
    setTotal(res.total);
    setItems(res.items);
  }, [filters, page, sortBy, sortDir, confidenceFilter, billingFilter, tokenCat]);

  useEffect(() => {
    load();
  }, [load]);

  const toggleSort = (col: string) => {
    if (sortBy === col) setSortDir((d) => (d === "desc" ? "asc" : "desc"));
    else {
      setSortBy(col);
      setSortDir("desc");
    }
  };

  const copyMarkdown = (row: CostEventRow) => {
    const calc = row.costCalculation;
    const md = [
      `### Cost Calculation — \`${row.id}\``,
      `- **Timestamp:** \`${row.timestamp}\``,
      `- **Agent / Model:** ${row.agentId} / \`${row.model || "unknown"}\` (${row.provider || "unknown"})`,
      `- **Confidence / Billing Mode:** \`${row.pricingConfidence}\` / \`${row.billingMode}\``,
      `- **Pricing Version:** \`${row.pricingVersion || "unavailable"}\` (effective \`${calc?.effectiveDateUsed || "N/A"}\`)`,
      `- **Tokens:** input=${row.inputTokens ?? "null"}, cacheRead=${row.cacheReadTokens ?? "null"}, cacheWrite=${row.cacheWriteTokens ?? "null"}, output=${row.outputTokens ?? "null"}, reasoning=${row.reasoningTokens ?? "null"}`,
      `- **Rates ($/1M):** \`${JSON.stringify(calc?.ratesPer1M || {})}\``,
      `- **Formula:** \`${calc?.formula || "N/A"}\``,
      `- **Unrounded USD:** \`${calc?.unroundedUsd ?? "Unavailable"}\``,
      `- **Displayed USD:** ${formatUsd(row.estimatedUsd)}`,
    ].join("\n");
    navigator.clipboard?.writeText(md);
    setCopiedId(row.id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-5">
        <h1 className="text-2xl font-semibold tracking-tight">Cost Explorer</h1>
        <p className="text-sm text-[var(--ink-muted)] mt-1">
          Inspect request-level pricing provenance, unit rates, and exact formulas ({total.toLocaleString()} matching requests).
        </p>
      </div>

      {/* Explorer Filters */}
      <section className="flex flex-wrap gap-2 mb-4 text-xs">
        <select
          value={tokenCat}
          onChange={(e) => { setPage(0); setTokenCat(e.target.value); }}
          className="px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)]"
        >
          <option value="">All token categories</option>
          <option value="input">Has uncached input</option>
          <option value="cache_read">Has cache read</option>
          <option value="cache_write">Has cache write</option>
          <option value="output">Has output</option>
          <option value="reasoning">Has reasoning</option>
        </select>

        <select
          value={confidenceFilter}
          onChange={(e) => { setPage(0); setConfidenceFilter(e.target.value); }}
          className="px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)]"
        >
          <option value="">All pricing confidence</option>
          <option value="exact">Exact official</option>
          <option value="alias">Alias official</option>
          <option value="historical">Historical rate</option>
          <option value="current_for_historical">Current rate (no history)</option>
          <option value="custom">Custom user rate</option>
          <option value="unavailable">Unavailable (unpriced)</option>
        </select>

        <select
          value={billingFilter}
          onChange={(e) => { setPage(0); setBillingFilter(e.target.value); }}
          className="px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)]"
        >
          <option value="">All billing modes</option>
          <option value="standard">Standard</option>
          <option value="long_context">Long context</option>
          <option value="batch">Batch</option>
          <option value="priority">Priority</option>
          <option value="local">Local</option>
        </select>
      </section>

      <section className="panel-surface overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-[var(--ink-faint)] border-b border-[var(--border)] bg-[var(--surface-raised)]">
                <th className="py-2.5 px-3 w-8" />
                <th className="py-2.5 px-2 font-medium cursor-pointer" onClick={() => toggleSort("timestamp")}>
                  <span className="inline-flex items-center gap-1">Time <ArrowUpDown className="w-3 h-3" /></span>
                </th>
                <th className="py-2.5 px-2 font-medium">Agent / Model</th>
                <th className="py-2.5 px-2 font-medium text-right cursor-pointer" onClick={() => toggleSort("input_tokens")}>
                  Uncached In
                </th>
                <th className="py-2.5 px-2 font-medium text-right cursor-pointer" onClick={() => toggleSort("cache_read_tokens")}>
                  Cache Read
                </th>
                <th className="py-2.5 px-2 font-medium text-right cursor-pointer" onClick={() => toggleSort("output_tokens")}>
                  Output
                </th>
                <th className="py-2.5 px-2 font-medium">Confidence</th>
                <th className="py-2.5 px-3 font-medium text-right cursor-pointer" onClick={() => toggleSort("estimated_usd")}>
                  <span className="inline-flex items-center gap-1">Est. USD <ArrowUpDown className="w-3 h-3" /></span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((r) => {
                const isOpen = expandedId === r.id;
                const calc = r.costCalculation;
                return (
                  <>
                    <tr
                      key={r.id}
                      onClick={() => setExpandedId(isOpen ? null : r.id)}
                      className="border-b border-[var(--border)] hover:bg-[var(--surface-inset)]/60 cursor-pointer"
                    >
                      <td className="py-2 px-3 text-[var(--ink-faint)]">
                        {isOpen ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
                      </td>
                      <td className="py-2 px-2 font-mono-tech whitespace-nowrap">{r.timestamp.slice(0, 19).replace("T", " ")}</td>
                      <td className="py-2 px-2">
                        <span className="font-medium">{r.agentId}</span> ·{" "}
                        <span className="font-mono-tech">{r.model || "unknown"}</span>
                      </td>
                      <td className="py-2 px-2 text-right num-tabular">{formatTokens(r.inputTokens)}</td>
                      <td className="py-2 px-2 text-right num-tabular">{formatTokens(r.cacheReadTokens)}</td>
                      <td className="py-2 px-2 text-right num-tabular">{formatTokens(r.outputTokens)}</td>
                      <td className="py-2 px-2">
                        <span
                          className={`pastel-pill ${
                            r.pricingConfidence === "unavailable"
                              ? "pill-peach"
                              : r.pricingConfidence === "exact" || r.pricingConfidence === "alias"
                                ? "pill-sage"
                                : "pill-butter"
                          }`}
                        >
                          {r.pricingConfidence}
                        </span>
                      </td>
                      <td className="py-2 px-3 text-right num-tabular font-semibold">{formatUsd(r.estimatedUsd)}</td>
                    </tr>
                    {isOpen && (
                      <tr key={`${r.id}-detail`} className="bg-[var(--surface-inset)]/50 border-b border-[var(--border)]">
                        <td colSpan={8} className="p-4">
                          <div className="flex flex-wrap items-start justify-between gap-4">
                            <div className="space-y-1.5 text-xs flex-1 min-w-[260px]">
                              <div>
                                <strong className="text-[var(--ink)]">Formula:</strong>{" "}
                                <code className="font-mono-tech text-[11px] bg-[var(--surface)] px-1.5 py-0.5 rounded border border-[var(--border)]">
                                  {calc?.formula || "Pricing unavailable for this model"}
                                </code>
                              </div>
                              <div className="text-[var(--ink-muted)]">
                                Pricing version: <strong>{r.pricingVersion || "—"}</strong> · Effective date:{" "}
                                <strong>{calc?.effectiveDateUsed || "N/A"}</strong> · Billing mode:{" "}
                                <strong>{r.billingMode}</strong> · Unrounded USD:{" "}
                                <code className="font-mono-tech">{calc?.unroundedUsd ?? "Unavailable"}</code>
                              </div>
                              <div className="text-[var(--ink-muted)] font-mono-tech text-[11px]">
                                Session: {r.sessionId} · Source record: {r.sourceRecordId}
                              </div>
                            </div>
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                copyMarkdown(r);
                              }}
                              className="btn-tactile text-xs shrink-0"
                            >
                              {copiedId === r.id ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                              {copiedId === r.id ? "Copied Markdown" : "Copy Calculation as Markdown"}
                            </button>
                          </div>
                        </td>
                      </tr>
                    )}
                  </>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="flex items-center justify-between px-4 py-3 border-t border-[var(--border)] text-xs text-[var(--ink-muted)]">
          <span>
            Showing {items.length === 0 ? 0 : page * limit + 1}–{page * limit + items.length} of {total}
          </span>
          <div className="flex gap-2">
            <button type="button" disabled={page === 0} onClick={() => setPage((p) => p - 1)} className="btn-tactile px-2.5 py-1">
              Prev
            </button>
            <button type="button" disabled={(page + 1) * limit >= total} onClick={() => setPage((p) => p + 1)} className="btn-tactile px-2.5 py-1">
              Next
            </button>
          </div>
        </div>
      </section>
    </ShellFrame>
  );
}

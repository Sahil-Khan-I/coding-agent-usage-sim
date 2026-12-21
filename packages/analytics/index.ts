export function formatTokens(n: number | null | undefined): string {
  if (n === null || n === undefined) return "Unavailable";
  if (n >= 1_000_000_000) return `${(n / 1_000_000_000).toFixed(2)}B`;
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return `${Math.round(n)}`;
}

export function formatUsd(usd: number | null | undefined): string {
  if (usd === null || usd === undefined) return "Unavailable";
  if (usd >= 100) return `$${usd.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
  if (usd >= 0.01) return `$${usd.toFixed(2)}`;
  if (usd > 0) return "<$0.01";
  return "$0.00";
}

export function formatDurationMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "Unmeasured";
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const secs = ms / 1000;
  if (secs < 60) return `${secs.toFixed(1)}s`;
  const mins = Math.floor(secs / 60);
  const rem = Math.round(secs % 60);
  if (mins < 60) return `${mins}m ${rem}s`;
  const hrs = Math.floor(mins / 60);
  return `${hrs}h ${mins % 60}m`;
}

export function formatPct(ratio: number | null | undefined): string {
  if (ratio === null || ratio === undefined) return "Unavailable";
  const pct = ratio * 100;
  if (pct > 0 && pct < 1) return "<1%";
  return `${pct.toFixed(1)}%`;
}

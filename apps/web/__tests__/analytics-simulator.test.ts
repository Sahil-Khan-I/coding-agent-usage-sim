import { describe, expect, it } from "vitest";
import { formatDurationMs, formatPct, formatTokens, formatUsd } from "@agentscope/analytics";
import { computeLocalEconomics } from "@agentscope/simulator";

describe("@agentscope/analytics formatters", () => {
  it("keeps null values as Unavailable or Unmeasured", () => {
    expect(formatTokens(null)).toBe("Unavailable");
    expect(formatUsd(undefined)).toBe("Unavailable");
    expect(formatPct(null)).toBe("Unavailable");
    expect(formatDurationMs(null)).toBe("Unmeasured");
  });

  it("formats token, currency, and duration values consistently", () => {
    expect(formatTokens(1_500_000)).toBe("1.50M");
    expect(formatUsd(12.345)).toBe("$12.35");
    expect(formatDurationMs(65_000)).toBe("1m 5s");
    expect(formatPct(0.423)).toBe("42.3%");
  });
});

describe("@agentscope/simulator local economics", () => {
  it("distinguishes measured throughput from theoretical estimate", () => {
    const measured = computeLocalEconomics({
      hardwareName: "Mac Studio",
      vramOrMemoryGb: 96,
      modelParamsB: 32,
      quantBits: 4,
      hardwareCostUsd: 4000,
      amortizationMonths: 36,
      utilizationHoursPerDay: 6,
      systemWatts: 120,
      electricityUsdPerKwh: 0.15,
      measuredTokensPerSec: 42.5,
      dailyTokens: 1_000_000,
      baselineApiUsdPerMonth: 250,
    });
    expect(measured.throughputSource).toBe("measured");
    expect(measured.tokensPerSecUsed).toBe(42.5);
    expect(measured.fitsInMemory).toBe(true);
    expect(measured.breakEvenMonths).not.toBeNull();

    const estimated = computeLocalEconomics({
      hardwareName: "Laptop",
      vramOrMemoryGb: 8,
      modelParamsB: 70,
      quantBits: 4,
      hardwareCostUsd: 1500,
      amortizationMonths: 24,
      utilizationHoursPerDay: 4,
      systemWatts: 80,
      electricityUsdPerKwh: 0.15,
      measuredTokensPerSec: null,
      dailyTokens: 500_000,
      baselineApiUsdPerMonth: 100,
    });
    expect(estimated.throughputSource).toBe("estimated");
    expect(estimated.fitsInMemory).toBe(false);
  });
});

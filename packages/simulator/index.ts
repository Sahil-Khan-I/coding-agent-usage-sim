export interface LocalEconomicsInput {
  hardwareName: string;
  vramOrMemoryGb: number;
  modelParamsB: number;
  quantBits: number;
  hardwareCostUsd: number;
  amortizationMonths: number;
  utilizationHoursPerDay: number;
  systemWatts: number;
  electricityUsdPerKwh: number;
  measuredTokensPerSec: number | null;
  dailyTokens: number;
  baselineApiUsdPerMonth: number;
}

export interface LocalEconomicsResult {
  estimatedMemoryGb: number;
  fitsInMemory: boolean;
  tokensPerSecUsed: number;
  throughputSource: "measured" | "estimated";
  monthlyElectricityUsd: number;
  monthlyAmortizationUsd: number;
  monthlyOperatingUsd: number;
  costPerMillionTokensUsd: number | null;
  breakEvenMonths: number | null;
  monthlySavingsVsApiUsd: number;
}

export function computeLocalEconomics(input: LocalEconomicsInput): LocalEconomicsResult {
  // Approximate model weights + KV cache overhead (~1.2x)
  const weightsGb = (input.modelParamsB * input.quantBits) / 8;
  const estimatedMemoryGb = Number((weightsGb * 1.22).toFixed(2));
  const fitsInMemory = estimatedMemoryGb <= input.vramOrMemoryGb;

  const throughputSource: "measured" | "estimated" =
    input.measuredTokensPerSec !== null && input.measuredTokensPerSec > 0
      ? "measured"
      : "estimated";
  const tokensPerSecUsed =
    throughputSource === "measured" && input.measuredTokensPerSec
      ? input.measuredTokensPerSec
      : Math.max(8, Number((180 / Math.max(1, input.modelParamsB * (input.quantBits / 4))).toFixed(1)));

  const monthlyKwh = (input.systemWatts / 1000) * input.utilizationHoursPerDay * 30;
  const monthlyElectricityUsd = Number((monthlyKwh * input.electricityUsdPerKwh).toFixed(2));
  const monthlyAmortizationUsd = Number(
    (input.hardwareCostUsd / Math.max(1, input.amortizationMonths)).toFixed(2)
  );
  const monthlyOperatingUsd = Number((monthlyElectricityUsd + monthlyAmortizationUsd).toFixed(2));

  const monthlyTokens = Math.max(0, input.dailyTokens) * 30;
  const costPerMillionTokensUsd =
    monthlyTokens > 0 ? Number(((monthlyOperatingUsd / monthlyTokens) * 1_000_000).toFixed(4)) : null;

  const monthlySavingsVsApiUsd = Number((input.baselineApiUsdPerMonth - monthlyOperatingUsd).toFixed(2));
  const monthlyNetVsElec = input.baselineApiUsdPerMonth - monthlyElectricityUsd;
  const breakEvenMonths =
    monthlyNetVsElec > 0 && input.hardwareCostUsd > 0
      ? Number((input.hardwareCostUsd / monthlyNetVsElec).toFixed(1))
      : null;

  return {
    estimatedMemoryGb,
    fitsInMemory,
    tokensPerSecUsed,
    throughputSource,
    monthlyElectricityUsd,
    monthlyAmortizationUsd,
    monthlyOperatingUsd,
    costPerMillionTokensUsd,
    breakEvenMonths,
    monthlySavingsVsApiUsd,
  };
}

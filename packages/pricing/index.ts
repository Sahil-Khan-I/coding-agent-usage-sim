import registry from "./models.json";

export interface ModelPriceEntry {
  id: string;
  aliases: string[];
  provider: string;
  displayName: string;
  tier: "frontier" | "standard" | "light" | "local";
  inputPer1M: number;
  outputPer1M: number;
  cacheReadPer1M: number;
  cacheWritePer1M: number;
  reasoningIncludedInOutput?: boolean;
  longContextThreshold?: number;
  longContextInputPer1M?: number;
  longContextOutputPer1M?: number;
  batchDiscount?: number;
  source: string;
  effectiveDate: string;
  lastVerifiedDate?: string;
  officialSourceUrl?: string;
  currency: string;
  pricingAvailability?: string;
}

export const PRICING_VERSION = registry.version;
export const PRICING_CURRENCY = registry.currency;
export const MODEL_PRICING_LIST = registry.models as ModelPriceEntry[];
export const CURRENCY_RATES_TO_USD = registry.currencyRatesToUsd;

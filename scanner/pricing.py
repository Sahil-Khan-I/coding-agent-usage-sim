"""Decimal-safe cost calculation engine & versioned historical pricing registry."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

DEFAULT_REGISTRY_PATH = Path(__file__).resolve().parent.parent / "packages" / "pricing" / "models.json"
ONE_MILLION = Decimal("1000000")


@dataclass
class CostCalculation:
    estimated_usd: Optional[float]
    unrounded_usd: Optional[Decimal]
    pricing_version: str
    pricing_confidence: str  # exact | alias | historical | current_for_historical | custom | unavailable
    billing_mode: str  # standard | long_context | batch | priority | local
    matched_model_id: Optional[str]
    provider: str
    effective_date_used: Optional[str]
    official_source_url: Optional[str]
    formula: str
    rates_per_1m: dict[str, str]
    tokens_used: dict[str, int]
    tool_charge_usd: str = "0"

    def to_metadata(self) -> dict[str, Any]:
        return {
            "unroundedUsd": str(self.unrounded_usd) if self.unrounded_usd is not None else None,
            "pricingVersion": self.pricing_version,
            "pricingConfidence": self.pricing_confidence,
            "billingMode": self.billing_mode,
            "matchedModelId": self.matched_model_id,
            "provider": self.provider,
            "effectiveDateUsed": self.effective_date_used,
            "officialSourceUrl": self.official_source_url,
            "formula": self.formula,
            "ratesPer1M": self.rates_per_1m,
            "tokensUsed": self.tokens_used,
            "toolChargeUsd": self.tool_charge_usd,
        }


class PricingRegistry:
    def __init__(
        self,
        registry_data: dict[str, Any],
        custom_prices: Optional[dict[str, dict[str, Any]]] = None,
        model_overrides: Optional[dict[str, dict[str, Any]]] = None,
    ):
        self.version: str = str(registry_data.get("version") or "2026.12.3")
        self.currency: str = str(registry_data.get("currency") or "USD")
        self.updated_at: str = str(registry_data.get("updatedAt") or "")
        self.models: list[dict[str, Any]] = list(registry_data.get("models") or [])
        self.currency_rates: dict[str, float] = dict(
            registry_data.get("currencyRatesToUsd") or {"USD": 1.0}
        )
        self.custom_prices: dict[str, dict[str, Any]] = dict(custom_prices or {})
        self.model_overrides: dict[str, dict[str, Any]] = dict(model_overrides or {})

    @classmethod
    def load(
        cls,
        path: Optional[Path] = None,
        custom_prices: Optional[dict[str, dict[str, Any]]] = None,
        model_overrides: Optional[dict[str, dict[str, Any]]] = None,
    ) -> "PricingRegistry":
        p = path or DEFAULT_REGISTRY_PATH
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls(data, custom_prices=custom_prices, model_overrides=model_overrides)

    @staticmethod
    def classify_provider(model: Optional[str]) -> str:
        m = (model or "").lower()
        if not m or m in ("unknown", "default", "auto"):
            return "unknown"
        if any(k in m for k in ("claude", "opus", "sonnet", "haiku")):
            return "anthropic"
        if "gpt" in m or re.match(r"^o[134](-|$)", m) or "codex" in m:
            return "openai"
        if "gemini" in m:
            return "google"
        if "grok" in m:
            return "xai"
        if "codestral" in m or "mistral" in m or "devstral" in m:
            return "mistral"
        if "glm" in m or "zhipu" in m or "bigmodel" in m:
            return "zhipu"
        if "kimi" in m or "moonshot" in m:
            return "moonshot"
        if "mai-" in m or m.startswith("mai"):
            return "microsoft"
        if "deepseek" in m:
            return "deepseek"
        if "qwen" in m:
            return "qwen"
        if "groq" in m:
            return "groq"
        if "together" in m:
            return "together"
        if "fireworks" in m:
            return "fireworks"
        if "cerebras" in m:
            return "cerebras"
        if "llama" in m or "ollama" in m or "lmstudio" in m or "mlx" in m or "local" in m:
            return "local"
        return "other"

    @staticmethod
    def classify_tier(model: Optional[str]) -> str:
        m = (model or "").lower()
        if any(k in m for k in ("ollama", "lmstudio", "mlx", "llama.cpp", "vllm", "local-open-weight")):
            return "local"
        if any(k in m for k in ("haiku", "flash", "mini", "nano", "lite", "small", "codestral", "groq", "cerebras")):
            return "light"
        if any(k in m for k in ("opus", "gpt-5.4", "gpt-6", "o3", "gemini-2.5-pro", "gemini-3-pro", "grok-4", "-pro", "ultra")):
            return "frontier"
        return "standard"

    def resolve(
        self,
        model: Optional[str],
        event_timestamp: Optional[str] = None,
    ) -> tuple[Optional[dict[str, Any]], str, Optional[str]]:
        """
        Resolve model pricing without ever silently substituting another model's pricing
        for an unknown model. Returns (spec, confidence, effective_date_used).
        """
        m = (model or "").strip().lower()
        if not m:
            return None, "unavailable", None

        if m in self.custom_prices:
            spec = dict(self.custom_prices[m])
            return spec, "custom", spec.get("effectiveDate")

        if m in self.model_overrides:
            target = (self.model_overrides[m].get("target_model_id") or "").strip().lower()
            if target and target != m:
                ov_spec, ov_conf, ov_eff = self.resolve(target, event_timestamp=event_timestamp)
                if ov_spec is not None:
                    return ov_spec, "alias", ov_eff

        matched_entry: Optional[dict[str, Any]] = None
        match_kind = "unavailable"
        for entry in self.models:
            if m == entry["id"].lower():
                matched_entry = entry
                match_kind = "exact"
                break

        if matched_entry is None:
            for entry in self.models:
                for alias in entry.get("aliases", []):
                    al = alias.lower()
                    if m == al or (len(al) >= 5 and (m.startswith(al + "-") or m.startswith(al + "@") or m.startswith(al + ":"))):
                        matched_entry = entry
                        match_kind = "alias"
                        break
                if matched_entry is not None:
                    break

        if matched_entry is None:
            return None, "unavailable", None

        if matched_entry.get("pricingAvailability") == "dynamic_actual_only":
            return None, "unavailable", None

        # Historical pricing lookup if timestamp is provided
        ev_day = event_timestamp[:10] if event_timestamp and len(event_timestamp) >= 10 else None
        eff_date = matched_entry.get("effectiveDate")
        if ev_day and eff_date and ev_day < eff_date:
            for hr in matched_entry.get("historicalRates") or []:
                h_from = hr.get("effectiveFrom") or "0000-00-00"
                h_to = hr.get("effectiveTo") or "9999-99-99"
                if h_from <= ev_day <= h_to:
                    hist_spec = dict(matched_entry)
                    hist_spec.update({
                        "inputPer1M": hr["inputPer1M"],
                        "outputPer1M": hr["outputPer1M"],
                        "cacheReadPer1M": hr.get("cacheReadPer1M", 0.0),
                        "cacheWritePer1M": hr.get("cacheWritePer1M", 0.0),
                        "source": hr.get("source") or matched_entry.get("source"),
                    })
                    return hist_spec, "historical", h_from
            # No historical entry covers ev_day -> explicitly mark using current pricing
            return dict(matched_entry), "current_for_historical", eff_date

        return dict(matched_entry), match_kind, eff_date

    def calculate(
        self,
        model: Optional[str],
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        reasoning_tokens: int = 0,
        context_tokens: Optional[int] = None,
        event_timestamp: Optional[str] = None,
        batch: bool = False,
        priority: bool = False,
        tool_charge_usd: float = 0.0,
        reference_model: Optional[str] = None,
    ) -> CostCalculation:
        spec, confidence, eff_date = self.resolve(model, event_timestamp=event_timestamp)
        if spec is None and reference_model:
            ref_spec, _, ref_eff = self.resolve(reference_model, event_timestamp=event_timestamp)
            if ref_spec is not None:
                spec = ref_spec
                confidence = "reference_scenario"
                eff_date = ref_eff
        provider = spec.get("provider") if spec else self.classify_provider(model)

        tok_dict = {
            "input": max(0, int(input_tokens)),
            "output": max(0, int(output_tokens)),
            "cacheRead": max(0, int(cache_read_tokens)),
            "cacheWrite": max(0, int(cache_write_tokens)),
            "reasoning": max(0, int(reasoning_tokens)),
        }

        if spec is None:
            return CostCalculation(
                estimated_usd=None,
                unrounded_usd=None,
                pricing_version=self.version,
                pricing_confidence="unavailable",
                billing_mode="standard",
                matched_model_id=None,
                provider=provider,
                effective_date_used=None,
                official_source_url=None,
                formula="Pricing unavailable for unverified/unknown model",
                rates_per_1m={},
                tokens_used=tok_dict,
            )

        p_in = Decimal(str(spec.get("inputPer1M", 0)))
        p_out = Decimal(str(spec.get("outputPer1M", 0)))
        p_cr = Decimal(str(spec.get("cacheReadPer1M", 0)))
        p_cw = Decimal(str(spec.get("cacheWritePer1M", 0)))

        billing_mode = "local" if provider == "local" else "standard"
        lc_thresh = spec.get("longContextThreshold")
        if lc_thresh and context_tokens and context_tokens >= int(lc_thresh):
            billing_mode = "long_context"
            p_in = Decimal(str(spec.get("longContextInputPer1M", p_in)))
            p_out = Decimal(str(spec.get("longContextOutputPer1M", p_out)))
            if spec.get("longContextCacheReadPer1M") is not None:
                p_cr = Decimal(str(spec["longContextCacheReadPer1M"]))

        multiplier = Decimal("1")
        if batch and spec.get("batchDiscount"):
            multiplier *= Decimal(str(spec["batchDiscount"]))
            billing_mode = "batch"
        elif priority and spec.get("priorityMultiplier"):
            multiplier *= Decimal(str(spec["priorityMultiplier"]))
            billing_mode = "priority"

        reasoning_included = bool(spec.get("reasoningIncludedInOutput", True))
        extra_reasoning = 0 if reasoning_included else tok_dict["reasoning"]
        billable_out = tok_dict["output"] + extra_reasoning

        d_in = (Decimal(tok_dict["input"]) * p_in) / ONE_MILLION
        d_out = (Decimal(billable_out) * p_out) / ONE_MILLION
        d_cr = (Decimal(tok_dict["cacheRead"]) * p_cr) / ONE_MILLION
        d_cw = (Decimal(tok_dict["cacheWrite"]) * p_cw) / ONE_MILLION
        d_tool = Decimal(str(tool_charge_usd))

        unrounded = (d_in + d_out + d_cr + d_cw) * multiplier + d_tool

        parts = [
            f"({tok_dict['input']} * ${p_in}/1M)",
            f"({billable_out} * ${p_out}/1M)",
        ]
        if tok_dict["cacheRead"] > 0:
            parts.append(f"({tok_dict['cacheRead']} * ${p_cr}/1M)")
        if tok_dict["cacheWrite"] > 0:
            parts.append(f"({tok_dict['cacheWrite']} * ${p_cw}/1M)")
        formula = " + ".join(parts)
        if multiplier != Decimal("1"):
            formula = f"({formula}) * {multiplier}"
        if d_tool > Decimal("0"):
            formula = f"{formula} + ${d_tool} tools"
        if not reasoning_included and tok_dict["reasoning"] > 0:
            formula += f" [includes {tok_dict['reasoning']} separately billed reasoning tokens]"
        elif reasoning_included and tok_dict["reasoning"] > 0:
            formula += f" [reasoning {tok_dict['reasoning']} already inside output]"

        return CostCalculation(
            estimated_usd=float(unrounded),
            unrounded_usd=unrounded,
            pricing_version=self.version,
            pricing_confidence=confidence,
            billing_mode=billing_mode,
            matched_model_id=spec.get("id"),
            provider=provider,
            effective_date_used=eff_date,
            official_source_url=spec.get("officialSourceUrl"),
            formula=formula,
            rates_per_1m={
                "input": str(p_in),
                "output": str(p_out),
                "cacheRead": str(p_cr),
                "cacheWrite": str(p_cw),
            },
            tokens_used=tok_dict,
            tool_charge_usd=str(d_tool),
        )

    def estimate_usd(
        self,
        model: Optional[str],
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cache_read_tokens: int = 0,
        cache_write_tokens: int = 0,
        reasoning_tokens: int = 0,
        context_tokens: Optional[int] = None,
        event_timestamp: Optional[str] = None,
        batch: bool = False,
        priority: bool = False,
    ) -> tuple[Optional[float], str, bool]:
        calc = self.calculate(
            model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_write_tokens=cache_write_tokens,
            reasoning_tokens=reasoning_tokens,
            context_tokens=context_tokens,
            event_timestamp=event_timestamp,
            batch=batch,
            priority=priority,
        )
        return calc.estimated_usd, calc.pricing_version, calc.matched_model_id is not None

    def convert_to_usd(self, amount: float, currency: str) -> float:
        rate = float(self.currency_rates.get(currency.upper(), 1.0))
        return float(Decimal(str(amount)) * Decimal(str(rate)))

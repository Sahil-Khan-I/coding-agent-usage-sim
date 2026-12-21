"""Versioned model pricing registry and API-equivalent cost calculation."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Optional


DEFAULT_REGISTRY_PATH = Path(__file__).resolve().parent.parent / "packages" / "pricing" / "models.json"


class PricingRegistry:
    def __init__(self, registry_data: dict[str, Any], custom_prices: Optional[dict[str, dict[str, Any]]] = None):
        self.version: str = str(registry_data.get("version") or "2026.12.1")
        self.currency: str = str(registry_data.get("currency") or "USD")
        self.updated_at: str = str(registry_data.get("updatedAt") or "")
        self.models: list[dict[str, Any]] = list(registry_data.get("models") or [])
        self.tier_fallbacks: dict[str, dict[str, float]] = dict(registry_data.get("tierFallbacks") or {})
        self.custom_prices: dict[str, dict[str, Any]] = dict(custom_prices or {})

    @classmethod
    def load(cls, path: Optional[Path] = None, custom_prices: Optional[dict[str, dict[str, Any]]] = None) -> "PricingRegistry":
        p = path or DEFAULT_REGISTRY_PATH
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls(data, custom_prices=custom_prices)

    @staticmethod
    def classify_provider(model: Optional[str]) -> str:
        m = (model or "").lower()
        if not m or m in ("unknown", "default", "auto"):
            return "unknown"
        if any(k in m for k in ("claude", "opus", "sonnet", "haiku", "fable", "mythos")):
            return "anthropic"
        if "gpt" in m or re.match(r"^o[134](-|$)", m) or "codex" in m:
            return "openai"
        if "gemini" in m:
            return "google"
        if "glm" in m or "zhipu" in m or "bigmodel" in m:
            return "zhipu"
        if "kimi" in m or "moonshot" in m:
            return "moonshot"
        if "deepseek" in m:
            return "deepseek"
        if "qwen" in m:
            return "qwen"
        if "minimax" in m:
            return "minimax"
        if any(k in m for k in ("llama", "mistral", "codestral", "devstral", "gemma", "phi", "ollama", "local")):
            return "local"
        return "other"

    @staticmethod
    def classify_tier(model: Optional[str]) -> str:
        m = (model or "").lower()
        if any(k in m for k in ("llama", "mistral", "codestral", "devstral", "gemma", "phi", "ollama", "local")):
            return "local"
        if any(k in m for k in ("haiku", "flash", "mini", "nano", "lite", "small", "spark")):
            return "light"
        if any(k in m for k in ("fable", "mythos", "opus", "gpt-5.4", "gpt-5-pro", "gpt-6", "o3", "o3-pro", "-pro", "ultra")):
            return "frontier"
        return "standard"

    def resolve(self, model: Optional[str]) -> tuple[dict[str, Any], bool]:
        m = (model or "").strip().lower()
        if m and m in self.custom_prices:
            return self.custom_prices[m], True

        for entry in self.models:
            if m == entry["id"].lower():
                return entry, True
            for alias in entry.get("aliases", []):
                if alias.lower() in m:
                    return entry, True

        tier = self.classify_tier(m)
        fallback = self.tier_fallbacks.get(tier, self.tier_fallbacks.get("standard", {}))
        return {
            "id": m or "unknown",
            "provider": self.classify_provider(m),
            "displayName": model or "Unknown model",
            "tier": tier,
            "inputPer1M": float(fallback.get("inputPer1M", 2.0)),
            "outputPer1M": float(fallback.get("outputPer1M", 10.0)),
            "cacheReadPer1M": float(fallback.get("cacheReadPer1M", 0.2)),
            "cacheWritePer1M": float(fallback.get("cacheWritePer1M", 2.5)),
            "reasoningIncludedInOutput": True,
            "source": f"Tier fallback ({tier})",
            "effectiveDate": self.updated_at,
            "currency": self.currency,
        }, False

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
        batch: bool = False,
    ) -> tuple[float, str, bool]:
        spec, matched = self.resolve(model)
        p_in = float(spec.get("inputPer1M", 0.0))
        p_out = float(spec.get("outputPer1M", 0.0))
        p_cr = float(spec.get("cacheReadPer1M", 0.0))
        p_cw = float(spec.get("cacheWritePer1M", 0.0))

        lc_thresh = spec.get("longContextThreshold")
        if lc_thresh and context_tokens and context_tokens > int(lc_thresh):
            p_in = float(spec.get("longContextInputPer1M", p_in))
            p_out = float(spec.get("longContextOutputPer1M", p_out))

        extra_reasoning = 0 if spec.get("reasoningIncludedInOutput", True) else reasoning_tokens
        total = (
            max(0, input_tokens) * p_in
            + max(0, output_tokens + extra_reasoning) * p_out
            + max(0, cache_read_tokens) * p_cr
            + max(0, cache_write_tokens) * p_cw
        ) / 1_000_000.0

        if batch and spec.get("batchDiscount"):
            total *= float(spec["batchDiscount"])
        return round(total, 8), self.version, matched

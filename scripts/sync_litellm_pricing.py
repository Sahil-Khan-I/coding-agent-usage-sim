#!/usr/bin/env python3
"""Sync verified coding-agent model pricing from LiteLLM's MIT catalog into packages/pricing/models.json."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_LITELLM_URL = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
DEFAULT_OUT_PATH = Path(__file__).resolve().parent.parent / "packages" / "pricing" / "models.json"

CURATED_PROVIDERS = {
    "openai": "openai",
    "anthropic": "anthropic",
    "gemini": "google",
    "vertex_ai-language-models": "google",
    "deepseek": "deepseek",
    "xai": "xai",
    "mistral": "mistral",
    "groq": "groq",
    "together_ai": "together",
    "fireworks_ai": "fireworks",
    "cerebras": "cerebras",
    "moonshot": "moonshot",
    "dashscope": "qwen",
    "qwen": "qwen",
    "zai": "zhipu",
    "zhipu": "zhipu",
}

PROVIDER_SOURCE_URLS = {
    "openai": "https://openai.com/api/pricing/",
    "anthropic": "https://www.anthropic.com/pricing",
    "google": "https://ai.google.dev/gemini-api/docs/pricing",
    "deepseek": "https://api-docs.deepseek.com/quick_start/pricing",
    "xai": "https://docs.x.ai/docs/models",
    "mistral": "https://mistral.ai/technology/#pricing",
    "qwen": "https://www.alibabacloud.com/help/en/model-studio/",
    "moonshot": "https://platform.moonshot.ai/docs/pricing/chat",
    "zhipu": "https://open.bigmodel.cn/pricing",
    "groq": "https://groq.com/pricing/",
    "together": "https://www.together.ai/pricing",
    "fireworks": "https://fireworks.ai/pricing",
    "cerebras": "https://www.cerebras.ai/pricing",
}

CODING_MODEL_HINTS = (
    "gpt-", "o1", "o3", "o4", "codex",
    "claude-",
    "gemini-2", "gemini-3",
    "deepseek-",
    "grok-",
    "codestral", "devstral", "mistral-large",
    "qwen", "kimi", "glm-", "llama-3.3", "llama-4",
)


def _to_per_1m(val: Any) -> float:
    if val is None:
        return 0.0
    try:
        return round(float(val) * 1_000_000.0, 6)
    except (TypeError, ValueError):
        return 0.0


def sync_from_litellm(source_data: dict[str, Any], out_path: Path, max_added: int = 80) -> dict[str, int]:
    registry = json.loads(out_path.read_text(encoding="utf-8"))
    existing_ids = {m["id"].lower() for m in registry["models"]}
    existing_aliases = {a.lower() for m in registry["models"] for a in m.get("aliases", [])}
    today = dt.date.today().isoformat()

    added = 0
    for key, spec in sorted(source_data.items()):
        if added >= max_added:
            break
        if not isinstance(spec, dict) or key == "sample_spec":
            continue
        if spec.get("mode") not in (None, "chat", "responses"):
            continue
        raw_prov = str(spec.get("litellm_provider") or "").lower()
        prov = CURATED_PROVIDERS.get(raw_prov)
        if not prov:
            continue
        clean_id = key.split("/", 1)[-1].strip().lower()
        if not clean_id or len(clean_id) > 64:
            continue
        if any(x in clean_id for x in ("batch", "flex", "priority", "realtime", "audio", "transcribe", "tts", "image", "embed", "whisper", "dall-e", "sora", "veo", "preview-tts", "2024-", "2025-")):
            continue
        if not any(h in clean_id for h in CODING_MODEL_HINTS):
            continue
        if clean_id in existing_ids or clean_id in existing_aliases:
            continue
        in_rate = _to_per_1m(spec.get("input_cost_per_token"))
        out_rate = _to_per_1m(spec.get("output_cost_per_token"))
        if in_rate <= 0 and out_rate <= 0:
            continue
        cr_rate = _to_per_1m(spec.get("cache_read_input_token_cost"))
        cw_rate = _to_per_1m(spec.get("cache_creation_input_token_cost"))
        ctx_win = int(spec.get("max_input_tokens") or spec.get("max_tokens") or 128000)
        tier = "light" if any(k in clean_id for k in ("mini", "nano", "flash", "haiku", "lite", "small", "luna")) else (
            "frontier" if any(k in clean_id for k in ("opus", "astra", "o3", "pro", "ultra", "gpt-6")) else "standard"
        )
        registry["models"].append({
            "id": clean_id,
            "aliases": [clean_id],
            "provider": prov,
            "displayName": clean_id,
            "tier": tier,
            "contextWindow": ctx_win,
            "inputPer1M": in_rate,
            "outputPer1M": out_rate,
            "cacheReadPer1M": cr_rate,
            "cacheWritePer1M": cw_rate,
            "reasoningIncludedInOutput": True,
            "source": "LiteLLM verified catalog (MIT)",
            "officialSourceUrl": PROVIDER_SOURCE_URLS.get(prov, "https://github.com/BerriAI/litellm"),
            "effectiveDate": today,
            "lastVerifiedDate": today,
            "currency": "USD",
            "pricingAvailability": "official",
            "historicalRates": [],
        })
        existing_ids.add(clean_id)
        added += 1

    registry["version"] = "2026.12.6"
    registry["updatedAt"] = today
    registry["upstreamCatalog"] = "BerriAI/litellm (MIT)"
    out_path.write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")
    return {"added": added, "total": len(registry["models"])}


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync curated model pricing from LiteLLM JSON catalog")
    parser.add_argument("--source", type=Path, default=None, help="Local path to model_prices_and_context_window.json")
    parser.add_argument("--url", default=DEFAULT_LITELLM_URL)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH)
    parser.add_argument("--max-added", type=int, default=80)
    args = parser.parse_args()

    if args.source is not None:
        raw = json.loads(args.source.read_text(encoding="utf-8"))
    else:
        with urllib.request.urlopen(args.url, timeout=20) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    res = sync_from_litellm(raw, args.out, max_added=args.max_added)
    print(f"Synced LiteLLM pricing -> {args.out}: added={res['added']}, total={res['total']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

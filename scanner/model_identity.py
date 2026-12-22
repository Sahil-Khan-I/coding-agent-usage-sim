"""Model identification & provenance engine with explicit resolution states."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional

from scanner.pricing import PricingRegistry
from scanner.security.guards import sanitize_model_label

AMBIGUOUS_MODELS = frozenset({"auto", "default", "unknown", "router", "openrouter/auto"})


@dataclass
class ModelIdentity:
    raw_model: Optional[str]
    normalized_model: Optional[str]
    provider: str
    provider_model_id: Optional[str]
    model_family: Optional[str]
    model_version: Optional[str]
    resolution_method: str  # EXACT | VERIFIED_ALIAS | SESSION_METADATA | INFERRED | AMBIGUOUS | UNKNOWN
    resolution_confidence: str  # high | medium | low | none
    pricing_eligibility: str  # eligible | local_zero | metadata_only | unresolved_model | missing_tokens
    source_evidence: str

    def to_metadata(self) -> dict[str, Any]:
        return {
            "rawModel": self.raw_model,
            "normalizedModel": self.normalized_model,
            "provider": self.provider,
            "providerModelId": self.provider_model_id,
            "modelFamily": self.model_family,
            "modelVersion": self.model_version,
            "resolutionMethod": self.resolution_method,
            "resolutionConfidence": self.resolution_confidence,
            "pricingEligibility": self.pricing_eligibility,
            "sourceEvidence": self.source_evidence,
        }


def _extract_family_version(model: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if not model:
        return None, None
    m = model.lower().strip()
    ver_m = re.search(r"(\d+(?:\.\d+)?)", m)
    version = ver_m.group(1) if ver_m else None
    if m.startswith("claude-"):
        parts = m.split("-")
        fam = "-".join(parts[:2]) if len(parts) >= 2 else "claude"
        return fam, version
    if m.startswith("gpt-"):
        return "gpt", version
    if m.startswith("gemini-"):
        return "gemini", version
    if m.startswith("grok-"):
        return "grok", version
    if m.startswith("qwen"):
        return "qwen", version
    if m.startswith("deepseek"):
        return "deepseek", version
    if m.startswith("kimi"):
        return "kimi", version
    if m.startswith("glm"):
        return "glm", version
    if m.startswith("llama"):
        return "llama", version
    fam = m.split("-")[0].split(":")[0]
    return fam or None, version


def resolve_model_identity(
    raw_model: Optional[str],
    *,
    registry: Optional[PricingRegistry] = None,
    provider_hint: Optional[str] = None,
    evidence_level: str = "request",  # request | response | session_metadata | config
    source_evidence: str = "",
    has_tokens: bool = True,
    overrides: Optional[dict[str, dict[str, Any]]] = None,
) -> ModelIdentity:
    reg = registry or PricingRegistry.load()
    raw_clean = raw_model.strip() if isinstance(raw_model, str) and raw_model.strip() else None
    norm = sanitize_model_label(raw_clean) if raw_clean else None

    if not norm:
        prov = (provider_hint or "unknown").lower()
        return ModelIdentity(
            raw_model=raw_clean,
            normalized_model=None,
            provider=prov,
            provider_model_id=None,
            model_family=None,
            model_version=None,
            resolution_method="UNKNOWN",
            resolution_confidence="none",
            pricing_eligibility="unresolved_model" if has_tokens else "missing_tokens",
            source_evidence=source_evidence,
        )

    if norm in AMBIGUOUS_MODELS:
        return ModelIdentity(
            raw_model=raw_clean,
            normalized_model=norm,
            provider=(provider_hint or "unknown").lower(),
            provider_model_id=None,
            model_family=None,
            model_version=None,
            resolution_method="AMBIGUOUS",
            resolution_confidence="none",
            pricing_eligibility="unresolved_model" if has_tokens else "metadata_only",
            source_evidence=source_evidence,
        )

    # Check user auditable overrides first
    if overrides and norm in overrides:
        ov = overrides[norm]
        target = ov.get("target_model_id") or norm
        prov = ov.get("provider") or reg.classify_provider(target)
        fam, ver = _extract_family_version(target)
        return ModelIdentity(
            raw_model=raw_clean,
            normalized_model=target,
            provider=prov,
            provider_model_id=target,
            model_family=fam,
            model_version=ver,
            resolution_method="VERIFIED_ALIAS",
            resolution_confidence="high",
            pricing_eligibility="local_zero" if prov == "local" else ("eligible" if has_tokens else "missing_tokens"),
            source_evidence=source_evidence or "user_override",
        )

    spec, conf, _ = reg.resolve(norm)
    prov = (spec.get("provider") if spec else None) or (provider_hint.lower() if provider_hint else None) or reg.classify_provider(norm)
    fam, ver = _extract_family_version(spec.get("id") if spec else norm)

    if evidence_level == "session_metadata":
        method = "SESSION_METADATA"
        res_conf = "medium"
    elif evidence_level == "config":
        method = "INFERRED"
        res_conf = "low"
    elif conf == "exact":
        method = "EXACT"
        res_conf = "high"
    elif conf in ("alias", "historical", "current_for_historical", "custom"):
        method = "VERIFIED_ALIAS" if conf == "alias" else "EXACT"
        res_conf = "high"
    else:
        method = "EXACT" if evidence_level in ("request", "response") else "INFERRED"
        res_conf = "medium" if evidence_level in ("request", "response") else "low"

    if prov == "local":
        elig = "local_zero"
    elif not has_tokens:
        elig = "missing_tokens"
    elif spec is not None:
        elig = "eligible"
    else:
        elig = "unresolved_model"

    return ModelIdentity(
        raw_model=raw_clean,
        normalized_model=norm,
        provider=prov,
        provider_model_id=spec.get("id") if spec else norm,
        model_family=fam,
        model_version=ver,
        resolution_method=method,
        resolution_confidence=res_conf,
        pricing_eligibility=elig,
        source_evidence=source_evidence,
    )

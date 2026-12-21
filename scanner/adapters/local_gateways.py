"""Adapters for local inference engines (Ollama, LM Studio, llama.cpp, vLLM) and API gateways (OpenRouter, LiteLLM, custom JSONL)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Optional

from scanner.adapters.base import DiscoveryContext, ScanOptions, ScanResult, now_utc_iso
from scanner.parsers.readers import file_mtime_iso, parse_timestamp_iso, safe_json_load, stream_jsonl_incremental
from scanner.pricing import PricingRegistry
from scanner.schemas import (
    AdapterHealth,
    AgentCapabilities,
    AgentInstallation,
    CostBreakdown,
    FileCheckpoint,
    ScanCheckpoint,
    TokenBreakdown,
    UsageEvent,
)
from scanner.security.guards import hash_project_id, safe_project_label, sanitize_model_label


def _stable_id(*parts: str) -> str:
    return "ev_" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


class OllamaAdapter:
    id = "ollama"
    name = "Ollama"
    version = "1.0.0"

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        root = ctx.home / ".ollama"
        if not root.exists():
            return []
        return [
            AgentInstallation(
                id="ollama:local",
                agentId=self.id,
                name=self.name,
                rootPath=str(root),
                dataPaths=[str(root)],
                platform=ctx.os_name,
            )
        ]

    def capabilities(self, installation: AgentInstallation) -> AgentCapabilities:
        return AgentCapabilities(
            installationDiscovery="supported",
            sessionHistory="experimental",
            inputTokens="unavailable",
            outputTokens="unavailable",
            cachedTokens="unavailable",
            reasoningTokens="unavailable",
            toolCalls="unavailable",
            modelIdentification="partial",
            projectIdentification="unavailable",
            actualCost="unavailable",
            quotaInformation="unavailable",
            liveMonitoring="experimental",
            historicalImport="experimental",
            notes=["Ollama server logs do not reliably store per-turn token counts; detects installed models and server activity."],
        )

    def scan(
        self,
        installation: AgentInstallation,
        checkpoint: Optional[ScanCheckpoint] = None,
        options: Optional[ScanOptions] = None,
    ) -> ScanResult:
        cp = checkpoint or ScanCheckpoint(agentId=self.id)
        new_files_cp: dict[str, FileCheckpoint] = dict(cp.files)
        events: list[UsageEvent] = []
        files_examined = 0
        for dp in installation.data_paths:
            manifests = Path(dp) / "models" / "manifests"
            if manifests.exists():
                for mf in manifests.rglob("*"):
                    if not mf.is_file():
                        continue
                    files_examined += 1
                    st = mf.stat()
                    prev = new_files_cp.get(str(mf))
                    if prev and prev.mtime_ns == st.st_mtime_ns:
                        continue
                    model_name = sanitize_model_label(f"{mf.parent.name}:{mf.name}")
                    ts = file_mtime_iso(mf) or now_utc_iso()
                    src_id = f"manifest:{mf.parent.name}:{mf.name}"
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            provider="local",
                            model=model_name,
                            sessionId=f"ollama_{mf.parent.name}",
                            timestamp=ts,
                            eventType="session_start",
                            cost=CostBreakdown(actualUsd=0.0, estimatedUsd=0.0),
                            status="model_installed",
                            sourceRecordId=src_id,
                            sourceSchemaVersion="ollama-manifest-v1",
                            measurement="observed",
                            metadata={"provenance": "ollama.models.manifests"},
                        )
                    )
                    new_files_cp[str(mf)] = FileCheckpoint(
                        path=str(mf), inode=st.st_ino, size=st.st_size, mtime_ns=st.st_mtime_ns, byte_offset=st.st_size
                    )
        return ScanResult(
            events=events,
            checkpoint=ScanCheckpoint(agentId=self.id, files=new_files_cp, updatedAt=now_utc_iso()),
            files_examined=files_examined,
        )

    def health_check(self, ctx: Optional[DiscoveryContext] = None) -> AdapterHealth:
        found = self.discover(ctx or DiscoveryContext())
        return AdapterHealth(
            agentId=self.id,
            status="healthy" if found else "unavailable",
            message="Found ~/.ollama" if found else "No ~/.ollama directory detected",
            checkedAt=now_utc_iso(),
        )


class LMStudioAdapter:
    id = "lm_studio"
    name = "LM Studio"
    version = "1.0.0"

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        candidates = [ctx.home / ".lmstudio", ctx.home / ".cache" / "lm-studio"]
        existing = [p for p in candidates if p.exists()]
        if not existing:
            return []
        return [
            AgentInstallation(
                id="lm_studio:local",
                agentId=self.id,
                name=self.name,
                rootPath=str(existing[0]),
                dataPaths=[str(p) for p in existing],
                platform=ctx.os_name,
            )
        ]

    def capabilities(self, installation: AgentInstallation) -> AgentCapabilities:
        return AgentCapabilities(
            installationDiscovery="supported",
            sessionHistory="partial",
            inputTokens="partial",
            outputTokens="partial",
            cachedTokens="unavailable",
            reasoningTokens="unavailable",
            toolCalls="unavailable",
            modelIdentification="partial",
            projectIdentification="unavailable",
            actualCost="supported",
            quotaInformation="unavailable",
            liveMonitoring="partial",
            historicalImport="partial",
            notes=["Parses LM Studio conversation JSON files when present; local inference API cost is $0.00."],
        )

    def scan(
        self,
        installation: AgentInstallation,
        checkpoint: Optional[ScanCheckpoint] = None,
        options: Optional[ScanOptions] = None,
    ) -> ScanResult:
        cp = checkpoint or ScanCheckpoint(agentId=self.id)
        new_files_cp: dict[str, FileCheckpoint] = dict(cp.files)
        events: list[UsageEvent] = []
        files_examined = 0
        for dp in installation.data_paths:
            conv_dir = Path(dp) / "conversations"
            if not conv_dir.exists():
                continue
            for jf in sorted(conv_dir.rglob("*.json"), key=str):
                files_examined += 1
                st = jf.stat()
                prev = new_files_cp.get(str(jf))
                if prev and prev.mtime_ns == st.st_mtime_ns and prev.size == st.st_size:
                    continue
                obj = safe_json_load(jf)
                ts = file_mtime_iso(jf) or now_utc_iso()
                model = None
                if isinstance(obj, dict):
                    model = sanitize_model_label(str(obj.get("lastUsedModel") or obj.get("model") or ""))
                src_id = f"conv:{jf.stem}"
                events.append(
                    UsageEvent(
                        id=_stable_id(self.id, src_id),
                        agentId=self.id,
                        provider="local",
                        model=model,
                        sessionId=f"lms_{jf.stem}",
                        timestamp=ts,
                        eventType="session_start",
                        cost=CostBreakdown(actualUsd=0.0, estimatedUsd=0.0),
                        status="ok",
                        sourceRecordId=src_id,
                        sourceSchemaVersion="lmstudio-conv-v1",
                        measurement="observed",
                        metadata={"provenance": "lmstudio.conversations"},
                    )
                )
                new_files_cp[str(jf)] = FileCheckpoint(
                    path=str(jf), inode=st.st_ino, size=st.st_size, mtime_ns=st.st_mtime_ns, byte_offset=st.st_size
                )
        return ScanResult(
            events=events,
            checkpoint=ScanCheckpoint(agentId=self.id, files=new_files_cp, updatedAt=now_utc_iso()),
            files_examined=files_examined,
        )

    def health_check(self, ctx: Optional[DiscoveryContext] = None) -> AdapterHealth:
        found = self.discover(ctx or DiscoveryContext())
        return AdapterHealth(
            agentId=self.id,
            status="healthy" if found else "unavailable",
            message="Found LM Studio directory" if found else "No LM Studio directory detected",
            checkedAt=now_utc_iso(),
        )


class GatewayJsonlAdapter:
    """Adapter for LiteLLM, OpenRouter, vLLM, llama.cpp, and OpenAI-compatible JSONL logs."""

    def __init__(self, agent_id: str, name: str, rel_dirs: list[str], pricing: Optional[PricingRegistry] = None):
        self.id = agent_id
        self.name = name
        self.version = "1.0.0"
        self.rel_dirs = rel_dirs
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        found = [ctx.home / r for r in self.rel_dirs if (ctx.home / r).exists()]
        for d in ctx.custom_dirs:
            if d.name == self.id or any(d.glob("*.jsonl")):
                found.append(d)
        if not found:
            return []
        uniq = list(dict.fromkeys(str(p) for p in found))
        return [
            AgentInstallation(
                id=f"{self.id}:local",
                agentId=self.id,
                name=self.name,
                rootPath=uniq[0],
                dataPaths=uniq,
                platform=ctx.os_name,
            )
        ]

    def capabilities(self, installation: AgentInstallation) -> AgentCapabilities:
        return AgentCapabilities(
            installationDiscovery="supported",
            sessionHistory="experimental",
            inputTokens="experimental",
            outputTokens="experimental",
            cachedTokens="experimental",
            reasoningTokens="unavailable",
            toolCalls="unavailable",
            modelIdentification="experimental",
            projectIdentification="unavailable",
            actualCost="experimental",
            quotaInformation="unavailable",
            liveMonitoring="experimental",
            historicalImport="experimental",
            notes=[f"Parses normalized OpenAI-compatible usage JSONL exports for {self.name}."],
        )

    def scan(
        self,
        installation: AgentInstallation,
        checkpoint: Optional[ScanCheckpoint] = None,
        options: Optional[ScanOptions] = None,
    ) -> ScanResult:
        opts = options or ScanOptions()
        cp = checkpoint or ScanCheckpoint(agentId=self.id)
        new_files_cp: dict[str, FileCheckpoint] = dict(cp.files)
        events: list[UsageEvent] = []
        files_examined = 0
        corrupted = 0

        for dp in installation.data_paths:
            base = Path(dp)
            if not base.is_dir():
                continue
            for jf in sorted(base.rglob("*.jsonl"), key=str):
                files_examined += 1
                f_key = str(jf)
                rec_iter, updated_cp, stats = stream_jsonl_incremental(jf, new_files_cp.get(f_key))
                corrupted += stats["corrupted"]
                new_files_cp[f_key] = updated_cp
                fallback_ts = file_mtime_iso(jf) or now_utc_iso()

                for offset, obj in rec_iter:
                    ts = parse_timestamp_iso(obj.get("timestamp") or obj.get("created")) or fallback_ts
                    model = sanitize_model_label(str(obj.get("model") or ""))
                    usage = obj.get("usage") if isinstance(obj.get("usage"), dict) else obj
                    inp = usage.get("prompt_tokens") or usage.get("input_tokens")
                    out = usage.get("completion_tokens") or usage.get("output_tokens")
                    cr = usage.get("cached_tokens") or usage.get("cache_read_input_tokens")
                    inp_i = int(inp) if inp is not None else None
                    out_i = int(out) if out is not None else None
                    cr_i = int(cr) if cr is not None else None
                    act = obj.get("cost_usd") or obj.get("total_cost")
                    act_f = float(act) if act is not None else None
                    est_f = None
                    p_ver = None
                    if inp_i is not None or out_i is not None:
                        est_f, p_ver, _ = self.pricing.estimate_usd(
                            model,
                            input_tokens=inp_i or 0,
                            output_tokens=out_i or 0,
                            cache_read_tokens=cr_i or 0,
                        )
                    proj_raw = obj.get("cwd") or obj.get("project")
                    proj_id = hash_project_id(str(proj_raw)) if proj_raw else None
                    if proj_id and proj_id in opts.excluded_project_ids:
                        continue
                    sess_id = str(obj.get("session_id") or f"{self.id}_{jf.stem}")
                    src_id = str(obj.get("id") or f"{jf.name}:{offset}")
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            provider=self.pricing.classify_provider(model) if model else self.id,
                            model=model,
                            sessionId=sess_id,
                            projectId=proj_id,
                            timestamp=ts,
                            durationMs=int(obj["duration_ms"]) if obj.get("duration_ms") is not None else None,
                            eventType="model_request",
                            tokens=TokenBreakdown(input=inp_i, output=out_i, cacheRead=cr_i),
                            cost=CostBreakdown(actualUsd=act_f, estimatedUsd=est_f, pricingVersion=p_ver),
                            status=str(obj.get("status") or "ok"),
                            sourceRecordId=src_id,
                            sourceSchemaVersion="openai-compat-jsonl-v1",
                            measurement="observed",
                            metadata={"projectLabel": safe_project_label(str(proj_raw)) if proj_raw else None, "provenance": f"{self.id}.jsonl"},
                        )
                    )

        return ScanResult(
            events=events,
            checkpoint=ScanCheckpoint(agentId=self.id, files=new_files_cp, updatedAt=now_utc_iso()),
            files_examined=files_examined,
            corrupted_records=corrupted,
        )

    def health_check(self, ctx: Optional[DiscoveryContext] = None) -> AdapterHealth:
        found = self.discover(ctx or DiscoveryContext())
        return AdapterHealth(
            agentId=self.id,
            status="healthy" if found else "unavailable",
            message=f"Found {self.name} logs" if found else f"No {self.name} directory detected",
            checkedAt=now_utc_iso(),
        )

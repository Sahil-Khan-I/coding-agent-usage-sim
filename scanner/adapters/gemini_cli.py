"""Gemini CLI adapter (~/.gemini/tmp/*/chats/*.json)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Optional

from scanner.adapters.base import (
    DiscoveryContext,
    ScanOptions,
    ScanResult,
    classify_tool,
    now_utc_iso,
    tool_category_to_event_type,
)
from scanner.parsers.readers import file_mtime_iso, parse_timestamp_iso, safe_json_load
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
from scanner.security.guards import sanitize_model_label


def _stable_id(*parts: str) -> str:
    return "ev_" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


class GeminiCliAdapter:
    id = "gemini_cli"
    name = "Gemini CLI"
    version = "1.0.0"

    def __init__(self, pricing: Optional[PricingRegistry] = None):
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        root = ctx.home / ".gemini"
        tmp_dir = root / "tmp"
        settings = root / "settings.json"
        has_chats = tmp_dir.exists() and any(tmp_dir.glob("*/chats/*.json"))
        if not has_chats and not settings.exists():
            return []
        return [
            AgentInstallation(
                id="gemini_cli:local",
                agentId=self.id,
                name=self.name,
                rootPath=str(root),
                dataPaths=[str(root)],
                platform=ctx.os_name,
                enabled=True,
            )
        ]

    def capabilities(self, installation: AgentInstallation) -> AgentCapabilities:
        return AgentCapabilities(
            installationDiscovery="supported",
            sessionHistory="supported",
            inputTokens="supported",
            outputTokens="supported",
            cachedTokens="supported",
            reasoningTokens="supported",
            toolCalls="supported",
            modelIdentification="supported",
            projectIdentification="partial",
            actualCost="unavailable",
            quotaInformation="unavailable",
            liveMonitoring="partial",
            historicalImport="supported",
            notes=["Gemini CLI emits projectHash rather than raw workspace paths in chat logs."],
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

        chat_files: list[Path] = []
        for dp in installation.data_paths:
            base = Path(dp)
            tmp_dir = base / "tmp"
            if tmp_dir.exists():
                chat_files.extend(tmp_dir.glob("*/chats/*.json"))
            elif base.is_dir():
                chat_files.extend(base.glob("*.json"))

        events: list[UsageEvent] = []
        files_examined = 0
        corrupted = 0

        for cf in sorted(chat_files, key=str):
            files_examined += 1
            st = cf.stat()
            f_key = str(cf)
            prev = new_files_cp.get(f_key)
            if prev and prev.mtime_ns == st.st_mtime_ns and prev.size == st.st_size:
                continue

            obj = safe_json_load(cf)
            if not isinstance(obj, dict):
                corrupted += 1
                continue

            new_files_cp[f_key] = FileCheckpoint(
                path=f_key,
                inode=st.st_ino,
                size=st.st_size,
                mtime_ns=st.st_mtime_ns,
                byte_offset=st.st_size,
            )

            ph = obj.get("projectHash")
            project_id = f"proj_{str(ph)[:12]}" if isinstance(ph, str) and ph else None
            if project_id and project_id in opts.excluded_project_ids:
                continue

            sess_id = f"gemini_{cf.stem}"
            fallback_ts = file_mtime_iso(cf) or now_utc_iso()
            msgs = obj.get("messages")
            if not isinstance(msgs, list):
                continue

            for idx, msg in enumerate(msgs):
                if not isinstance(msg, dict):
                    continue
                ts = parse_timestamp_iso(msg.get("timestamp")) or fallback_ts
                mtype = msg.get("type")
                if mtype == "user":
                    src_id = f"{cf.name}:{idx}:user"
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            provider="google",
                            model=None,
                            sessionId=sess_id,
                            projectId=project_id,
                            timestamp=ts,
                            durationMs=None,
                            eventType="session_start" if idx == 0 else "model_request",
                            status="user_turn",
                            sourceRecordId=src_id,
                            sourceSchemaVersion="gemini-cli-json-v1",
                            measurement="observed",
                            metadata={"projectLabel": project_id, "provenance": "gemini_cli.user"},
                        )
                    )
                elif mtype == "gemini":
                    model = sanitize_model_label(str(msg.get("model") or ""))
                    toks = msg.get("tokens")
                    inp = out = cr = th = None
                    est_usd = None
                    p_ver = None
                    calc_meta = None
                    if isinstance(toks, dict):
                        raw_in = int(toks.get("input") or 0)
                        out = int(toks.get("output") or 0)
                        cr = int(toks.get("cached") or 0)
                        th = int(toks.get("thoughts") or 0)
                        inp = max(0, raw_in - cr)
                        calc = self.pricing.calculate(
                            model,
                            input_tokens=inp,
                            output_tokens=out,
                            cache_read_tokens=cr,
                            cache_write_tokens=0,
                            reasoning_tokens=th,
                            context_tokens=raw_in,
                            event_timestamp=ts,
                        )
                        est_usd = calc.estimated_usd
                        p_ver = calc.pricing_version
                        calc_meta = calc.to_metadata()
                    src_id = f"{cf.name}:{idx}:gemini"
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            provider=self.pricing.classify_provider(model) if model else "google",
                            model=model,
                            sessionId=sess_id,
                            projectId=project_id,
                            timestamp=ts,
                            durationMs=None,
                            eventType="model_request",
                            tokens=TokenBreakdown(
                                input=inp,
                                output=out,
                                cacheRead=cr,
                                cacheWrite=0 if toks is not None else None,
                                reasoning=th,
                            ),
                            cost=CostBreakdown(actualUsd=None, estimatedUsd=est_usd, pricingVersion=p_ver),
                            status="ok",
                            sourceRecordId=src_id,
                            sourceSchemaVersion="gemini-cli-json-v1",
                            measurement="observed",
                            metadata={
                                "projectLabel": project_id,
                                "costCalculation": calc_meta,
                                "provenance": "gemini_cli.tokens",
                            },
                        )
                    )

                    tcs = msg.get("toolCalls")
                    if isinstance(tcs, list):
                        for t_idx, tc in enumerate(tcs):
                            if not isinstance(tc, dict):
                                continue
                            tname = str(tc.get("name") or "unknown")
                            cat = classify_tool(tname)
                            t_src = f"{cf.name}:{idx}:tool:{t_idx}"
                            events.append(
                                UsageEvent(
                                    id=_stable_id(self.id, t_src),
                                    agentId=self.id,
                                    provider="google",
                                    model=model,
                                    sessionId=sess_id,
                                    projectId=project_id,
                                    timestamp=ts,
                                    durationMs=None,
                                    eventType=tool_category_to_event_type(cat),  # type: ignore[arg-type]
                                    status="ok",
                                    sourceRecordId=t_src,
                                    sourceSchemaVersion="gemini-cli-json-v1",
                                    measurement="observed",
                                    metadata={
                                        "projectLabel": project_id,
                                        "toolName": tname,
                                        "toolCategory": cat,
                                        "provenance": "gemini_cli.toolCalls",
                                    },
                                )
                            )

        return ScanResult(
            events=events,
            checkpoint=ScanCheckpoint(agentId=self.id, files=new_files_cp, updatedAt=now_utc_iso()),
            files_examined=files_examined,
            corrupted_records=corrupted,
        )

    def health_check(self, ctx: Optional[DiscoveryContext] = None) -> AdapterHealth:
        c = ctx or DiscoveryContext()
        found = self.discover(c)
        return AdapterHealth(
            agentId=self.id,
            status="healthy" if found else "unavailable",
            message=f"Found {len(found)} Gemini CLI installation(s)" if found else "No ~/.gemini CLI data detected",
            checkedAt=now_utc_iso(),
        )

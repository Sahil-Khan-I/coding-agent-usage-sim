"""GitHub Copilot CLI / SDK adapter (~/.copilot/session-state/*/events.jsonl and VS Code Copilot storage)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Optional

from scanner.adapters.base import (
    DiscoveryContext,
    ScanOptions,
    ScanResult,
    classify_tool,
    now_utc_iso,
    tool_category_to_event_type,
)
from scanner.parsers.readers import file_mtime_iso, parse_timestamp_iso, stream_jsonl_incremental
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


class CopilotAdapter:
    id = "copilot"
    name = "GitHub Copilot"
    version = "2.0.0"

    def __init__(self, pricing: Optional[PricingRegistry] = None):
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        env_home = ctx.env.get("COPILOT_HOME") or os.environ.get("COPILOT_HOME")
        candidates: list[Path] = []
        if env_home:
            p = Path(env_home).expanduser()
            if p.exists():
                candidates.append(p)
        for p in (
            ctx.home / ".copilot",
            ctx.home / ".config" / "github-copilot",
            ctx.home / "Library" / "Application Support" / "Code" / "User" / "globalStorage" / "github.copilot-chat",
            ctx.home / ".config" / "Code" / "User" / "globalStorage" / "github.copilot-chat",
        ):
            if p.exists() and p not in candidates:
                candidates.append(p)
        for d in ctx.custom_dirs:
            if ((d / "session-state").exists() or "copilot" in d.name.lower()) and d not in candidates:
                candidates.append(d)

        if not candidates:
            return []

        return [
            AgentInstallation(
                id="copilot:local",
                agentId=self.id,
                name=self.name,
                rootPath=str(candidates[0]),
                dataPaths=[str(p) for p in candidates],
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
            projectIdentification="supported",
            actualCost="unavailable",
            quotaInformation="unavailable",
            liveMonitoring="supported",
            historicalImport="supported",
            notes=[
                "Parses ~/.copilot/session-state/*/events.jsonl including session.usage_record token breakdowns and tool executions.",
                "VS Code Copilot Chat extension cloud-only history without local token telemetry is not fabricated.",
            ],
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

        event_files: list[Path] = []
        for dp in installation.data_paths:
            base = Path(dp)
            if not base.is_dir():
                continue
            ss = base / "session-state"
            if ss.exists():
                event_files.extend(ss.glob("*/events.jsonl"))
            elif (base / "events.jsonl").exists():
                event_files.append(base / "events.jsonl")

        seen_paths: set[Path] = set()
        dedup_files: list[Path] = []
        for p in sorted(event_files, key=str):
            rp = p.resolve(strict=False)
            if rp not in seen_paths:
                seen_paths.add(rp)
                dedup_files.append(p)

        events: list[UsageEvent] = []
        files_examined = 0
        corrupted = 0
        unsupported = 0
        seen_usage_ids: set[str] = set()

        for jf in dedup_files:
            files_examined += 1
            f_key = str(jf)
            f_cp = new_files_cp.get(f_key)
            rec_iter, updated_cp, stats = stream_jsonl_incremental(jf, f_cp)
            corrupted += stats["corrupted"]

            state = dict(updated_cp.state)
            session_id = str(state.get("session_id") or f"copilot_{jf.parent.name}")
            session_model: Optional[str] = state.get("session_model")
            project_id: Optional[str] = state.get("project_id")
            project_label: Optional[str] = state.get("project_label")
            fallback_ts = file_mtime_iso(jf) or now_utc_iso()

            for offset, obj in rec_iter:
                etype = obj.get("type")
                data = obj.get("data")
                if not isinstance(data, dict):
                    continue
                ts = parse_timestamp_iso(obj.get("timestamp") or data.get("startTime")) or fallback_ts

                if etype == "session.start":
                    raw_sid = data.get("sessionId") or jf.parent.name
                    session_id = f"copilot_{raw_sid}"
                    sel_m = sanitize_model_label(str(data.get("selectedModel") or ""))
                    if sel_m and sel_m != "auto":
                        session_model = sel_m
                    ctx_obj = data.get("context")
                    if isinstance(ctx_obj, dict) and ctx_obj.get("cwd"):
                        cwd = str(ctx_obj["cwd"])
                        project_id = hash_project_id(cwd)
                        project_label = safe_project_label(cwd)
                    if project_id and project_id in opts.excluded_project_ids:
                        break
                    src_id = f"start:{raw_sid}:{offset}"
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            provider=self.pricing.classify_provider(session_model) if session_model else "copilot",
                            model=session_model,
                            sessionId=session_id,
                            projectId=project_id,
                            timestamp=ts,
                            eventType="session_start",
                            status="ok",
                            sourceRecordId=src_id,
                            sourceSchemaVersion="copilot-events-v1",
                            measurement="observed",
                            metadata={
                                "projectLabel": project_label,
                                "copilotVersion": data.get("copilotVersion"),
                                "provenance": "copilot.session.start",
                            },
                        )
                    )
                elif etype == "session.auto_mode_resolved":
                    chosen = sanitize_model_label(str(data.get("chosenModel") or ""))
                    if chosen:
                        session_model = chosen
                elif etype == "session.usage_record":
                    usage = data.get("usage")
                    if not isinstance(usage, dict):
                        continue
                    acct = usage.get("accounting") if isinstance(usage.get("accounting"), dict) else {}
                    uid = str(acct.get("usageId") or obj.get("id") or f"{jf.parent.name}:{offset}")
                    if uid in seen_usage_ids:
                        continue
                    seen_usage_ids.add(uid)

                    raw_model = str(usage.get("model") or "")
                    model = sanitize_model_label(raw_model) or session_model
                    if model:
                        session_model = model

                    # Extract exact uncached input vs cache_read/cache_write from copilotUsage.tokenDetails if present
                    inp = int(usage.get("inputTokens") or 0)
                    out = int(usage.get("outputTokens") or 0)
                    cr = int(usage.get("cacheReadTokens") or 0)
                    cw = int(usage.get("cacheWriteTokens") or 0)
                    rs = int(usage.get("reasoningTokens") or 0)

                    cu = usage.get("copilotUsage")
                    uncached_inp: Optional[int] = None
                    if isinstance(cu, dict) and isinstance(cu.get("tokenDetails"), list):
                        for td in cu["tokenDetails"]:
                            if not isinstance(td, dict):
                                continue
                            ttype = td.get("tokenType")
                            tcnt = int(td.get("tokenCount") or 0)
                            if ttype == "input":
                                uncached_inp = tcnt
                            elif ttype == "cache_read":
                                cr = tcnt
                            elif ttype == "cache_write":
                                cw = tcnt
                            elif ttype == "output":
                                out = tcnt

                    if uncached_inp is None:
                        uncached_inp = max(0, inp - cr - cw)

                    dur_ms = int(usage["duration"]) if usage.get("duration") is not None else None
                    calc = self.pricing.calculate(
                        model,
                        input_tokens=uncached_inp,
                        output_tokens=out,
                        cache_read_tokens=cr,
                        cache_write_tokens=cw,
                        reasoning_tokens=rs,
                        context_tokens=uncached_inp + cr + cw,
                        event_timestamp=ts,
                    )
                    src_id = f"usage:{hashlib.sha256(uid.encode('utf-8')).hexdigest()[:20]}"
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            provider=calc.provider if model else "copilot",
                            model=model,
                            sessionId=session_id,
                            projectId=project_id,
                            timestamp=ts,
                            durationMs=dur_ms,
                            eventType="model_request",
                            tokens=TokenBreakdown(
                                input=uncached_inp,
                                output=out,
                                cacheRead=cr,
                                cacheWrite=cw,
                                reasoning=rs,
                            ),
                            cost=CostBreakdown(
                                actualUsd=None,
                                estimatedUsd=calc.estimated_usd,
                                pricingVersion=calc.pricing_version,
                            ),
                            status="ok",
                            sourceRecordId=src_id,
                            sourceSchemaVersion="copilot-events-v1",
                            measurement="observed",
                            metadata={
                                "projectLabel": project_label,
                                "rawModel": raw_model or None,
                                "costCalculation": calc.to_metadata(),
                                "provenance": "copilot.session.usage_record",
                            },
                        )
                    )
                elif etype == "tool.execution_complete":
                    tname = str(data.get("toolName") or "tool")
                    cat = classify_tool(tname)
                    ev_type = tool_category_to_event_type(cat)
                    tc_id = str(data.get("toolCallId") or f"{jf.parent.name}:{offset}")
                    is_err = data.get("success") is False
                    src_id = f"tool:{tc_id}"
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            provider=self.pricing.classify_provider(session_model) if session_model else "copilot",
                            model=session_model,
                            sessionId=session_id,
                            projectId=project_id,
                            timestamp=ts,
                            eventType="error" if is_err else ev_type,  # type: ignore[arg-type]
                            status="error" if is_err else "ok",
                            sourceRecordId=src_id,
                            sourceSchemaVersion="copilot-events-v1",
                            measurement="observed",
                            metadata={
                                "projectLabel": project_label,
                                "toolName": tname,
                                "toolCategory": cat,
                                "provenance": "copilot.tool.execution_complete",
                            },
                        )
                    )

            updated_cp.state = {
                "session_id": session_id,
                "session_model": session_model,
                "project_id": project_id,
                "project_label": project_label,
            }
            new_files_cp[f_key] = updated_cp

        return ScanResult(
            events=events,
            checkpoint=ScanCheckpoint(agentId=self.id, files=new_files_cp, updatedAt=now_utc_iso()),
            files_examined=files_examined,
            unsupported_records=unsupported,
            corrupted_records=corrupted,
        )

    def health_check(self, ctx: Optional[DiscoveryContext] = None) -> AdapterHealth:
        c = ctx or DiscoveryContext()
        found = self.discover(c)
        return AdapterHealth(
            agentId=self.id,
            status="healthy" if found else "unavailable",
            message=f"Found {len(found)} GitHub Copilot installation(s)" if found else "No GitHub Copilot data directory detected",
            checkedAt=now_utc_iso(),
        )

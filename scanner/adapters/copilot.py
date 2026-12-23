"""GitHub Copilot CLI / SDK adapter (~/.copilot/session-state/*/events.jsonl and VS Code Copilot storage)."""

from __future__ import annotations

import hashlib
import os
import sqlite3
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
from scanner.parsers.readers import (
    file_mtime_iso,
    open_sqlite_readonly,
    parse_timestamp_iso,
    stream_jsonl_incremental,
)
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
                "Imports structured assistant_usage_events from ~/.copilot/session-store.db when available; these can overlap JSONL events and are deduplicated.",
                "USD costs are API-equivalent estimates, not Copilot subscription charges; locally recorded AIU units are kept separate.",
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

        usage_dbs: list[Path] = []
        for dp in installation.data_paths:
            db_path = Path(dp) / "session-store.db"
            if db_path.is_file() and db_path not in usage_dbs:
                usage_dbs.append(db_path)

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
        session_contexts: dict[
            str, tuple[Optional[str], Optional[str], Optional[str]]
        ] = {}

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
            session_contexts[session_id] = (project_id, project_label, session_model)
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
                    session_contexts[session_id] = (
                        project_id,
                        project_label,
                        session_model,
                    )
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
                    session_contexts[session_id] = (
                        project_id,
                        project_label,
                        session_model,
                    )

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

        for db_path in sorted(usage_dbs, key=str):
            files_examined += 1
            try:
                st = db_path.stat()
                wal_path = Path(f"{db_path}-wal")
                wal_stat = wal_path.stat() if wal_path.exists() else None
            except OSError:
                continue

            f_key = str(db_path)
            prev = new_files_cp.get(f_key)
            wal_size = wal_stat.st_size if wal_stat else 0
            wal_mtime_ns = wal_stat.st_mtime_ns if wal_stat else 0
            if (
                prev
                and prev.mtime_ns == st.st_mtime_ns
                and prev.size == st.st_size
                and prev.state.get("wal_size") == wal_size
                and prev.state.get("wal_mtime_ns") == wal_mtime_ns
            ):
                continue

            con = open_sqlite_readonly(db_path)
            if con is None:
                continue
            con.row_factory = sqlite3.Row
            try:
                table = con.execute(
                    "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'assistant_usage_events'"
                ).fetchone()
                if table is None:
                    unsupported += 1
                else:
                    columns = {
                        row["name"]
                        for row in con.execute("PRAGMA table_info(assistant_usage_events)")
                    }
                    required = {
                        "session_id",
                        "created_at",
                        "model",
                        "input_tokens",
                        "output_tokens",
                    }
                    if not required.issubset(columns):
                        unsupported += 1
                    else:
                        optional = {
                            name: name if name in columns else f"NULL AS {name}"
                            for name in (
                                "id",
                                "event_id",
                                "cache_read_tokens",
                                "cache_write_tokens",
                                "reasoning_tokens",
                                "total_nano_aiu",
                                "request_multiplier",
                                "duration_ms",
                            )
                        }
                        rows = con.execute(
                            "SELECT "
                            + ", ".join(
                                [
                                    "session_id",
                                    "created_at",
                                    "model",
                                    "input_tokens",
                                    "output_tokens",
                                    *optional.values(),
                                ]
                            )
                            + " FROM assistant_usage_events WHERE session_id IS NOT NULL"
                        )
                        for row in rows:
                            raw_session_id = str(row["session_id"] or "")
                            ts = parse_timestamp_iso(row["created_at"])
                            if not raw_session_id or not ts:
                                unsupported += 1
                                continue

                            session_id = f"copilot_{raw_session_id}"
                            project_id, project_label, fallback_model = session_contexts.get(
                                session_id, (None, None, None)
                            )
                            if project_id and project_id in opts.excluded_project_ids:
                                continue

                            model = sanitize_model_label(
                                str(row["model"] or fallback_model or "")
                            )
                            raw_model = str(row["model"] or "")
                            try:
                                raw_input = int(row["input_tokens"] or 0)
                                output = int(row["output_tokens"] or 0)
                                cache_read = int(row["cache_read_tokens"] or 0)
                                cache_write = int(row["cache_write_tokens"] or 0)
                                reasoning = int(row["reasoning_tokens"] or 0)
                            except (TypeError, ValueError):
                                unsupported += 1
                                continue

                            input_tokens = max(0, raw_input - cache_read - cache_write)
                            calc = self.pricing.calculate(
                                model,
                                input_tokens=input_tokens,
                                output_tokens=output,
                                cache_read_tokens=cache_read,
                                cache_write_tokens=cache_write,
                                reasoning_tokens=reasoning,
                                context_tokens=input_tokens + cache_read + cache_write,
                                event_timestamp=ts,
                            )
                            record_id = row["event_id"] or row["id"]
                            if record_id is None:
                                unsupported += 1
                                continue
                            src_id = (
                                "session_store_usage:"
                                + hashlib.sha256(str(record_id).encode("utf-8")).hexdigest()[:20]
                            )
                            metadata = {
                                "projectLabel": project_label,
                                "rawModel": raw_model or None,
                                "costCalculation": calc.to_metadata(),
                                "provenance": "copilot.assistant_usage_events",
                            }
                            if row["total_nano_aiu"] is not None:
                                metadata["copilotTotalNanoAiu"] = int(row["total_nano_aiu"])
                            if row["request_multiplier"] is not None:
                                metadata["copilotRequestMultiplier"] = float(
                                    row["request_multiplier"]
                                )
                            try:
                                duration_ms = (
                                    int(row["duration_ms"])
                                    if row["duration_ms"] is not None
                                    else None
                                )
                            except (TypeError, ValueError):
                                duration_ms = None

                            events.append(
                                UsageEvent(
                                    id=_stable_id(self.id, src_id),
                                    agentId=self.id,
                                    provider=calc.provider if model else "copilot",
                                    model=model,
                                    sessionId=session_id,
                                    projectId=project_id,
                                    timestamp=ts,
                                    durationMs=duration_ms,
                                    eventType="model_request",
                                    tokens=TokenBreakdown(
                                        input=input_tokens,
                                        output=output,
                                        cacheRead=cache_read,
                                        cacheWrite=cache_write,
                                        reasoning=reasoning,
                                    ),
                                    cost=CostBreakdown(
                                        actualUsd=None,
                                        estimatedUsd=calc.estimated_usd,
                                        pricingVersion=calc.pricing_version,
                                    ),
                                    status="ok",
                                    sourceRecordId=src_id,
                                    sourceSchemaVersion="copilot-session-store-v1",
                                    measurement="observed",
                                    metadata=metadata,
                                )
                            )
            except sqlite3.Error:
                corrupted += 1
            finally:
                con.close()

            new_files_cp[f_key] = FileCheckpoint(
                path=f_key,
                inode=st.st_ino,
                size=st.st_size,
                mtime_ns=st.st_mtime_ns,
                byte_offset=st.st_size,
                state={"wal_size": wal_size, "wal_mtime_ns": wal_mtime_ns},
            )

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

"""Claude Code adapter (~/.claude/projects/*/*.jsonl and subagents)."""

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
from scanner.parsers.readers import file_mtime_iso, parse_timestamp_iso, safe_count_entries, safe_json_load, stream_jsonl_incremental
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

CC_AUTOMATED_HINTS = ("sdk", "exec", "headless", "action", "github")
CC_NON_PROMPT_PREFIXES = (
    "<command-",
    "<local-command",
    "<system-reminder>",
    "<task-notification>",
    "[Request interrupted",
    "Caveat: The messages below",
)


def _cc_mode(entrypoint: Any) -> str:
    e = str(entrypoint or "").lower()
    return "automated" if any(k in e for k in CC_AUTOMATED_HINTS) else "interactive"


def _cc_is_prompt(obj: dict[str, Any], msg: dict[str, Any]) -> bool:
    if obj.get("isMeta") or obj.get("isCompactSummary") or obj.get("isSidechain"):
        return False
    content = msg.get("content")
    has_attachment = False
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts: list[str] = []
        for b in content:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            if bt == "tool_result":
                return False
            if bt == "text":
                parts.append(str(b.get("text") or ""))
            elif bt in ("image", "document"):
                has_attachment = True
        text = " ".join(parts)
    else:
        return False
    s = text.lstrip()
    if not s:
        return has_attachment
    return not s.startswith(CC_NON_PROMPT_PREFIXES)


def _stable_id(*parts: str) -> str:
    raw = "|".join(parts)
    return "ev_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class ClaudeCodeAdapter:
    id = "claude_code"
    name = "Claude Code"
    version = "1.0.0"

    def __init__(self, pricing: Optional[PricingRegistry] = None):
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        env_dir = ctx.env.get("CLAUDE_CONFIG_DIR") or os.environ.get("CLAUDE_CONFIG_DIR")
        root = ctx.home / ".claude"
        claude_json = ctx.home / ".claude.json"
        candidates: list[Path] = []
        if env_dir:
            ep = Path(env_dir).expanduser()
            if ep.exists():
                candidates.append(ep)
        if root.exists() and root not in candidates:
            candidates.append(root)
        for d in ctx.custom_dirs:
            if ((d / "projects").exists() or d.name == ".claude") and d not in candidates:
                candidates.append(d)

        if not candidates and not claude_json.exists():
            return []

        primary_root = candidates[0] if candidates else claude_json
        data_paths = [str(p) for p in candidates]
        if claude_json.exists():
            data_paths.append(str(claude_json))

        settings = safe_json_load(primary_root / "settings.json") if primary_root.is_dir() else None
        meta: dict[str, Any] = {
            "skillsCount": safe_count_entries(primary_root / "skills") if primary_root.is_dir() else 0,
            "agentsCount": safe_count_entries(primary_root / "agents") if primary_root.is_dir() else 0,
        }
        if isinstance(settings, dict):
            meta["effortLevel"] = settings.get("effortLevel")

        return [
            AgentInstallation(
                id="claude_code:local",
                agentId=self.id,
                name=self.name,
                rootPath=str(primary_root),
                dataPaths=data_paths,
                platform=ctx.os_name,
                enabled=True,
                metadata=meta,
            )
        ]

    def capabilities(self, installation: AgentInstallation) -> AgentCapabilities:
        return AgentCapabilities(
            installationDiscovery="supported",
            sessionHistory="supported",
            inputTokens="supported",
            outputTokens="supported",
            cachedTokens="supported",
            reasoningTokens="partial",
            toolCalls="supported",
            modelIdentification="supported",
            projectIdentification="supported",
            actualCost="unavailable",
            quotaInformation="unavailable",
            liveMonitoring="supported",
            historicalImport="supported",
            notes=[
                "Deduplicates forked/resumed sessions by uuid and streamed assistant chunks by message.id.",
                "Reasoning presence is detected from thinking blocks; token breakdown for thinking is folded into output tokens by Anthropic.",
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

        files: list[tuple[Path, bool]] = []
        for dp in installation.data_paths:
            base = Path(dp)
            if not base.is_dir():
                continue
            proj_dir = base / "projects" if (base / "projects").is_dir() else base
            if proj_dir.exists():
                files.extend((p, False) for p in proj_dir.glob("*/*.jsonl"))
                files.extend((p, True) for p in proj_dir.glob("*/*/subagents/*.jsonl"))
                # Also support flat custom directories of jsonl files
                if proj_dir == base:
                    files.extend((p, False) for p in proj_dir.glob("*.jsonl"))

        seen_files: set[Path] = set()
        dedup_files: list[tuple[Path, bool]] = []
        def _sort_key(item: tuple[Path, bool]) -> tuple[bool, int, int, str]:
            p, is_sub = item
            try:
                mt = p.stat().st_mtime_ns
            except OSError:
                mt = 0
            return (is_sub, len(p.stem), mt, str(p))

        for p, is_sub in sorted(files, key=_sort_key):
            rp = p.resolve(strict=False)
            if rp not in seen_files:
                seen_files.add(rp)
                dedup_files.append((p, is_sub))

        events: list[UsageEvent] = []
        files_examined = 0
        corrupted = 0
        unsupported = 0

        # Per-message streaming accumulator across lines in this pass
        # mid -> dict with max usage values
        streamed_msgs: dict[str, dict[str, Any]] = {}
        seen_uuids: set[str] = set()
        seen_tool_ids: set[str] = set()

        for jf, is_sub in dedup_files:
            files_examined += 1
            f_key = str(jf)
            f_cp = new_files_cp.get(f_key)
            rec_iter, updated_cp, stats = stream_jsonl_incremental(jf, f_cp)
            corrupted += stats["corrupted"]
            new_files_cp[f_key] = updated_cp

            if is_sub:
                sess_id = f"cc_{jf.stem}"
                parent_sess_id: Optional[str] = f"cc_{jf.parent.parent.name}"
                proj_slug = jf.parent.parent.parent.name
            else:
                sess_id = f"cc_{jf.stem}"
                parent_sess_id = None
                proj_slug = jf.parent.name

            raw_proj = proj_slug if proj_slug and proj_slug != "projects" else str(jf.parent)
            project_id = hash_project_id(raw_proj)
            if project_id in opts.excluded_project_ids:
                continue
            project_label = safe_project_label(raw_proj)

            fallback_ts = file_mtime_iso(jf) or now_utc_iso()

            for offset, obj in rec_iter:
                t = obj.get("type")
                ts = parse_timestamp_iso(obj.get("timestamp")) or fallback_ts

                if obj.get("isCompactSummary") or t == "summary":
                    src_id = str(obj.get("uuid") or f"{jf.name}:{offset}:compact")
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            provider="anthropic",
                            model=None,
                            sessionId=sess_id,
                            parentSessionId=parent_sess_id,
                            projectId=project_id,
                            timestamp=ts,
                            durationMs=None,
                            eventType="context_compaction",
                            status="ok",
                            sourceRecordId=src_id,
                            sourceSchemaVersion="claude-jsonl-v1",
                            measurement="observed",
                            metadata={"projectLabel": project_label, "provenance": "claude.summary"},
                        )
                    )
                    continue

                if t not in ("user", "assistant"):
                    if t not in ("progress", "file-history-snapshot", "queue-operation", "system"):
                        unsupported += 1
                    continue

                msg = obj.get("message")
                if not isinstance(msg, dict):
                    continue

                uid = obj.get("uuid")
                if uid:
                    uid_s = str(uid)
                    if uid_s in seen_uuids:
                        continue
                    seen_uuids.add(uid_s)

                cwd = obj.get("cwd")
                if isinstance(cwd, str) and cwd:
                    project_id = hash_project_id(cwd)
                    if project_id in opts.excluded_project_ids:
                        continue
                    project_label = safe_project_label(cwd)

                mode = _cc_mode(obj.get("entrypoint"))
                is_sidechain = is_sub or bool(obj.get("isSidechain"))

                if t == "user":
                    if not is_sub and _cc_is_prompt(obj, msg):
                        src_id = str(uid or f"{jf.name}:{offset}:user")
                        meta: dict[str, Any] = {
                            "projectLabel": project_label,
                            "mode": mode,
                            "provenance": "claude.user_prompt",
                        }
                        if opts.opt_in_content:
                            c = msg.get("content")
                            if isinstance(c, str):
                                meta["contentPreview"] = c[:400]
                        events.append(
                            UsageEvent(
                                id=_stable_id(self.id, src_id),
                                agentId=self.id,
                                provider="anthropic",
                                model=None,
                                sessionId=sess_id,
                                parentSessionId=parent_sess_id,
                                projectId=project_id,
                                timestamp=ts,
                                durationMs=None,
                                eventType="session_start" if offset == 0 else "model_request",
                                status="user_turn",
                                sourceRecordId=src_id,
                                sourceSchemaVersion="claude-jsonl-v1",
                                measurement="observed",
                                metadata=meta,
                            )
                        )
                    # Check for tool_result errors
                    content = msg.get("content")
                    if isinstance(content, list):
                        for idx, b in enumerate(content):
                            if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
                                tid = str(b.get("tool_use_id") or f"{jf.name}:{offset}:{idx}")
                                src_id = f"err:{tid}"
                                events.append(
                                    UsageEvent(
                                        id=_stable_id(self.id, src_id),
                                        agentId=self.id,
                                        provider="anthropic",
                                        model=None,
                                        sessionId=sess_id,
                                        parentSessionId=parent_sess_id,
                                        projectId=project_id,
                                        timestamp=ts,
                                        durationMs=None,
                                        eventType="error",
                                        status="error",
                                        sourceRecordId=src_id,
                                        sourceSchemaVersion="claude-jsonl-v1",
                                        measurement="observed",
                                        metadata={"projectLabel": project_label, "toolUseId": tid, "provenance": "claude.tool_result.is_error"},
                                    )
                                )
                    continue

                # assistant message
                model_raw = str(msg.get("model") or "")
                if "synthetic" in model_raw.lower():
                    continue
                model = sanitize_model_label(model_raw)
                mid = str(msg.get("id") or uid or f"{jf.name}:{offset}")

                has_thinking = False
                content = msg.get("content")
                if isinstance(content, list):
                    for idx, b in enumerate(content):
                        if not isinstance(b, dict):
                            continue
                        bt = b.get("type")
                        if bt in ("thinking", "redacted_thinking"):
                            has_thinking = True
                        elif bt == "tool_use":
                            tid = str(b.get("id") or f"{mid}:tool:{idx}")
                            if tid in seen_tool_ids:
                                continue
                            seen_tool_ids.add(tid)
                            tool_name = str(b.get("name") or "unknown")
                            cat = classify_tool(tool_name)
                            ev_type = tool_category_to_event_type(cat)
                            t_meta: dict[str, Any] = {
                                "projectLabel": project_label,
                                "toolName": tool_name,
                                "toolCategory": cat,
                                "provenance": "claude.tool_use",
                            }
                            inp_obj = b.get("input")
                            if isinstance(inp_obj, dict) and inp_obj.get("file_path"):
                                t_meta["fileName"] = Path(str(inp_obj["file_path"])).name
                            events.append(
                                UsageEvent(
                                    id=_stable_id(self.id, f"tool:{tid}"),
                                    agentId=self.id,
                                    provider=self.pricing.classify_provider(model),
                                    model=model,
                                    sessionId=sess_id,
                                    parentSessionId=parent_sess_id,
                                    projectId=project_id,
                                    timestamp=ts,
                                    durationMs=None,
                                    eventType=ev_type,  # type: ignore[arg-type]
                                    status="ok",
                                    sourceRecordId=f"tool:{tid}",
                                    sourceSchemaVersion="claude-jsonl-v1",
                                    measurement="observed",
                                    metadata=t_meta,
                                )
                            )

                usage = msg.get("usage")
                if isinstance(usage, dict):
                    inp = int(usage.get("input_tokens") or 0)
                    out = int(usage.get("output_tokens") or 0)
                    cr = int(usage.get("cache_read_input_tokens") or 0)
                    cw = int(usage.get("cache_creation_input_tokens") or 0)

                    prev_state = updated_cp.state.get("msg_max", {})
                    prev_cp = prev_state.get(mid)
                    prev_rec = streamed_msgs.get(mid)
                    if prev_rec is None:
                        streamed_msgs[mid] = {
                            "sessionId": sess_id,
                            "parentSessionId": parent_sess_id,
                            "projectId": project_id,
                            "projectLabel": project_label,
                            "timestamp": ts,
                            "model": model,
                            "mode": mode,
                            "isSidechain": is_sidechain,
                            "hasThinking": has_thinking,
                            "input": max(inp, int(prev_cp["input"])) if prev_cp else inp,
                            "output": max(out, int(prev_cp["output"])) if prev_cp else out,
                            "cacheRead": max(cr, int(prev_cp["cacheRead"])) if prev_cp else cr,
                            "cacheWrite": max(cw, int(prev_cp["cacheWrite"])) if prev_cp else cw,
                        }
                    else:
                        prev_rec["input"] = max(int(prev_rec["input"]), inp)
                        prev_rec["output"] = max(int(prev_rec["output"]), out)
                        prev_rec["cacheRead"] = max(int(prev_rec["cacheRead"]), cr)
                        prev_rec["cacheWrite"] = max(int(prev_rec["cacheWrite"]), cw)
                        prev_rec["hasThinking"] = bool(prev_rec.get("hasThinking") or has_thinking)
                        if model and not prev_rec.get("model"):
                            prev_rec["model"] = model
                        streamed_msgs[mid] = prev_rec

                    # Persist latest max in file checkpoint state (bounded to last 200 ids per file)
                    msg_max = dict(updated_cp.state.get("msg_max", {}))
                    msg_max[mid] = {
                        "input": streamed_msgs[mid]["input"],
                        "output": streamed_msgs[mid]["output"],
                        "cacheRead": streamed_msgs[mid]["cacheRead"],
                        "cacheWrite": streamed_msgs[mid]["cacheWrite"],
                    }
                    if len(msg_max) > 200:
                        for k in list(msg_max.keys())[:-200]:
                            msg_max.pop(k, None)
                    updated_cp.state["msg_max"] = msg_max

        for mid, rec in streamed_msgs.items():
            inp = int(rec["input"])
            out = int(rec["output"])
            cr = int(rec["cacheRead"])
            cw = int(rec["cacheWrite"])
            ctx_sz = inp + cr + cw
            model = rec["model"]
            calc = self.pricing.calculate(
                model,
                input_tokens=inp,
                output_tokens=out,
                cache_read_tokens=cr,
                cache_write_tokens=cw,
                context_tokens=ctx_sz,
                event_timestamp=rec["timestamp"],
            )
            src_id = f"msg:{mid}"
            events.append(
                UsageEvent(
                    id=_stable_id(self.id, src_id),
                    agentId=self.id,
                    provider=calc.provider,
                    model=model,
                    sessionId=rec["sessionId"],
                    parentSessionId=rec["parentSessionId"],
                    projectId=rec["projectId"],
                    timestamp=rec["timestamp"],
                    durationMs=None,
                    eventType="model_request",
                    tokens=TokenBreakdown(
                        input=inp,
                        output=out,
                        cacheRead=cr,
                        cacheWrite=cw,
                        reasoning=None,
                    ),
                    cost=CostBreakdown(
                        actualUsd=None,
                        estimatedUsd=calc.estimated_usd if (inp + out + cr + cw) > 0 else None,
                        pricingVersion=calc.pricing_version,
                    ),
                    status="ok",
                    sourceRecordId=src_id,
                    sourceSchemaVersion="claude-jsonl-v1",
                    measurement="observed",
                    metadata={
                        "projectLabel": rec["projectLabel"],
                        "mode": rec["mode"],
                        "isSidechain": rec["isSidechain"],
                        "hasThinkingBlock": rec["hasThinking"],
                        "contextSizeTokens": ctx_sz,
                        "costCalculation": calc.to_metadata(),
                        "provenance": "claude.assistant.usage",
                    },
                )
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
            message=f"Found {len(found)} Claude Code installation(s)" if found else "No ~/.claude directory detected",
            checkedAt=now_utc_iso(),
        )

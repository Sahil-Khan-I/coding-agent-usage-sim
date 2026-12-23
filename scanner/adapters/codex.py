"""OpenAI Codex CLI adapter (~/.codex/sessions/**/*.jsonl, archived_sessions, state_5.sqlite, config.toml)."""

from __future__ import annotations

import hashlib
import os
import re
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
from scanner.parsers.readers import (
    file_mtime_iso,
    open_sqlite_readonly,
    parse_timestamp_iso,
    safe_count_entries,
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


class CodexAdapter:
    id = "codex"
    name = "OpenAI Codex CLI"
    version = "1.0.0"

    def __init__(self, pricing: Optional[PricingRegistry] = None):
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        env_home = ctx.env.get("CODEX_HOME") or os.environ.get("CODEX_HOME")
        candidates: list[Path] = []
        if env_home:
            ep = Path(env_home).expanduser()
            if ep.exists():
                candidates.append(ep)
        root = ctx.home / ".codex"
        if root.exists() and root not in candidates:
            candidates.append(root)
        for d in ctx.custom_dirs:
            if ((d / "sessions").exists() or (d / "archived_sessions").exists() or d.name == ".codex") and d not in candidates:
                candidates.append(d)

        if not candidates:
            return []

        primary = candidates[0]
        cfg = primary / "config.toml"
        effort = None
        if cfg.exists():
            try:
                m = re.search(r'^\s*model_reasoning_effort\s*=\s*"(\w+)"', cfg.read_text(encoding="utf-8", errors="ignore"), re.M)
                if m:
                    effort = m.group(1).lower()
            except OSError:
                pass

        return [
            AgentInstallation(
                id="codex:local",
                agentId=self.id,
                name=self.name,
                rootPath=str(primary),
                dataPaths=[str(c) for c in candidates],
                platform=ctx.os_name,
                enabled=True,
                metadata={
                    "skillsCount": safe_count_entries(primary / "skills"),
                    "defaultEffort": effort,
                },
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
                "Computes monotonic step deltas from cumulative total_token_usage counters and subtracts cached_input_tokens from input_tokens.",
                "Reasoning tokens are reported by Codex and included inside OpenAI output billing.",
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

        files: list[Path] = []
        sqlite_dbs: list[Path] = []
        for dp in installation.data_paths:
            base = Path(dp)
            if not base.is_dir():
                continue
            for sub_name in ("sessions", "archived_sessions"):
                sdir = base / sub_name
                if sdir.is_dir():
                    files.extend(sdir.rglob("*.jsonl"))
            if not (base / "sessions").is_dir() and not (base / "archived_sessions").is_dir():
                files.extend(base.rglob("*.jsonl"))
            for db_name in ("state_5.sqlite", "state_4.sqlite", "state.sqlite"):
                dbp = base / db_name
                if dbp.is_file():
                    sqlite_dbs.append(dbp)

        # Load thread metadata from Codex state_*.sqlite (read-only) for model fallback and parent links.
        threads_by_id: dict[str, dict[str, Any]] = {}
        threads_by_rollout: dict[str, dict[str, Any]] = {}
        rollout_thread_ids: dict[str, set[str]] = {}
        parent_edges: dict[str, set[str]] = {}
        for dbp in sqlite_dbs:
            con = open_sqlite_readonly(dbp)
            if not con:
                continue
            try:
                cur = con.cursor()
                tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "thread_spawn_edges" in tables:
                    for p_tid, c_tid in cur.execute("SELECT parent_thread_id, child_thread_id FROM thread_spawn_edges"):
                        if p_tid and c_tid:
                            parent_edges.setdefault(str(c_tid), set()).add(str(p_tid))
                if "threads" in tables:
                    cols = {r[1] for r in cur.execute("PRAGMA table_info(threads)").fetchall()}
                    want = [
                        c for c in (
                            "id", "rollout_path", "created_at", "updated_at", "source",
                            "model_provider", "cwd", "tokens_used", "archived", "archived_at",
                            "cli_version", "model", "reasoning_effort", "originator",
                        )
                        if c in cols
                    ]
                    if "id" in want:
                        for row in cur.execute(f"SELECT {', '.join(want)} FROM threads"):
                            rec = dict(zip(want, row))
                            tid = str(rec["id"])
                            threads_by_id[tid] = rec
                            rp = rec.get("rollout_path")
                            if rp:
                                rollout_name = str(Path(str(rp)).name)
                                threads_by_rollout[rollout_name] = rec
                                rollout_thread_ids.setdefault(rollout_name, set()).add(tid)
            except Exception:
                pass
            finally:
                con.close()

        ambiguous_rollouts = {
            rollout_name for rollout_name, thread_ids in rollout_thread_ids.items() if len(thread_ids) > 1
        }

        seen_paths: set[Path] = set()
        dedup_files: list[Path] = []
        for p in sorted(files, key=str):
            rp = p.resolve(strict=False)
            if rp not in seen_paths:
                seen_paths.add(rp)
                dedup_files.append(p)

        events: list[UsageEvent] = []
        files_examined = 0
        corrupted = 0
        unsupported = 0

        for jf in dedup_files:
            files_examined += 1
            f_key = str(jf)
            f_cp = new_files_cp.get(f_key)
            rec_iter, updated_cp, stats = stream_jsonl_incremental(jf, f_cp)
            corrupted += stats["corrupted"]

            # Restore cumulative state across incremental scans
            state = dict(updated_cp.state)
            max_totals: dict[str, int] = dict(
                state.get("max_totals")
                or {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning": 0}
            )
            prev_total_sum = int(state.get("prev_total_sum") or 0)
            thread_rec = threads_by_rollout.get(jf.name)
            session_model: Optional[str] = state.get("session_model") or (
                sanitize_model_label(str(thread_rec["model"])) if thread_rec and thread_rec.get("model") else None
            )
            project_id: Optional[str] = state.get("project_id")
            project_label: Optional[str] = state.get("project_label")
            if not project_id and thread_rec and thread_rec.get("cwd"):
                project_id = hash_project_id(str(thread_rec["cwd"]))
                project_label = safe_project_label(str(thread_rec["cwd"]))
            session_mode: str = str(state.get("session_mode") or "interactive")
            effort: Optional[str] = state.get("effort")
            sess_id = f"codex_{jf.stem}"
            parent_sess_id: Optional[str] = None
            if thread_rec and jf.name not in ambiguous_rollouts:
                parent_thread_ids = parent_edges.get(str(thread_rec["id"]), set())
                if len(parent_thread_ids) == 1:
                    parent_thread_id = next(iter(parent_thread_ids))
                    parent_thread = threads_by_id.get(parent_thread_id)
                    if parent_thread:
                        parent_rollout = parent_thread.get("rollout_path")
                        if parent_rollout:
                            parent_rollout_name = str(Path(str(parent_rollout)).name)
                            if parent_rollout_name not in ambiguous_rollouts:
                                parent_sess_id = f"codex_{Path(str(parent_rollout)).stem}"
                        else:
                            parent_sess_id = f"codex_{parent_thread_id}"
            latest_ts = file_mtime_iso(jf) or now_utc_iso()

            for offset, obj in rec_iter:
                ts = parse_timestamp_iso(obj.get("timestamp")) or latest_ts
                latest_ts = ts
                t = obj.get("type")
                p = obj.get("payload")
                if not isinstance(p, dict):
                    continue

                if t == "session_meta":
                    orig = str(p.get("originator") or p.get("source") or "").lower()
                    if any(k in orig for k in ("exec", "sdk", "mcp", "api")):
                        session_mode = "automated"
                    cwd = p.get("cwd")
                    if isinstance(cwd, str) and cwd:
                        project_id = hash_project_id(cwd)
                        project_label = safe_project_label(cwd)
                    if project_id and project_id in opts.excluded_project_ids:
                        break
                    src_id = f"{jf.name}:{offset}:session_meta"
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            provider="openai",
                            model=session_model,
                            sessionId=sess_id,
                            parentSessionId=parent_sess_id,
                            projectId=project_id,
                            timestamp=ts,
                            durationMs=None,
                            eventType="session_start",
                            status="ok",
                            sourceRecordId=src_id,
                            sourceSchemaVersion="codex-jsonl-v1",
                            measurement="observed",
                            metadata={"projectLabel": project_label, "mode": session_mode, "provenance": "codex.session_meta"},
                        )
                    )
                elif t == "turn_context":
                    cwd = p.get("cwd")
                    if isinstance(cwd, str) and cwd:
                        project_id = hash_project_id(cwd)
                        project_label = safe_project_label(cwd)
                    if project_id and project_id in opts.excluded_project_ids:
                        break
                    if p.get("model"):
                        session_model = sanitize_model_label(str(p["model"]))
                    if p.get("effort"):
                        effort = str(p["effort"]).lower()
                elif t == "response_item":
                    pt = p.get("type")
                    if pt in ("function_call", "custom_tool_call"):
                        tool_name = str(p.get("name") or "unknown")
                        cat = classify_tool(tool_name)
                        ev_type = tool_category_to_event_type(cat)
                        call_id = str(p.get("call_id") or f"{jf.name}:{offset}")
                        src_id = f"tool:{call_id}"
                        events.append(
                            UsageEvent(
                                id=_stable_id(self.id, src_id),
                                agentId=self.id,
                                provider=self.pricing.classify_provider(session_model) if session_model else "openai",
                                model=session_model,
                                sessionId=sess_id,
                                parentSessionId=parent_sess_id,
                                projectId=project_id,
                                timestamp=ts,
                                durationMs=None,
                                eventType=ev_type,  # type: ignore[arg-type]
                                status="ok",
                                sourceRecordId=src_id,
                                sourceSchemaVersion="codex-jsonl-v1",
                                measurement="observed",
                                metadata={
                                    "projectLabel": project_label,
                                    "toolName": tool_name,
                                    "toolCategory": cat,
                                    "mode": session_mode,
                                    "provenance": f"codex.{pt}",
                                },
                            )
                        )
                    elif pt in ("function_call_output", "custom_tool_call_output"):
                        output_str = str(p.get("output") or "")
                        is_err = "error" in output_str[:120].lower() or "exit code: 1" in output_str[:120].lower()
                        if is_err:
                            call_id = str(p.get("call_id") or f"{jf.name}:{offset}")
                            src_id = f"tool_err:{call_id}:{offset}"
                            events.append(
                                UsageEvent(
                                    id=_stable_id(self.id, src_id),
                                    agentId=self.id,
                                    provider=self.pricing.classify_provider(session_model) if session_model else "openai",
                                    model=session_model,
                                    sessionId=sess_id,
                                    parentSessionId=parent_sess_id,
                                    projectId=project_id,
                                    timestamp=ts,
                                    durationMs=None,
                                    eventType="error",
                                    status="error",
                                    sourceRecordId=src_id,
                                    sourceSchemaVersion="codex-jsonl-v1",
                                    measurement="observed",
                                    metadata={"projectLabel": project_label, "provenance": f"codex.{pt}"},
                                )
                            )
                elif t == "event_msg":
                    et = p.get("type")
                    if et == "token_count":
                        info = p.get("info")
                        if not isinstance(info, dict):
                            continue
                        last_u = info.get("last_token_usage")
                        last_ctx = int(last_u.get("input_tokens") or 0) if isinstance(last_u, dict) else None
                        tot = info.get("total_token_usage")
                        if not isinstance(tot, dict):
                            continue
                        inp = int(tot.get("input_tokens") or 0)
                        out = int(tot.get("output_tokens") or 0)
                        cr = int(tot.get("cached_input_tokens") or 0)
                        cw = int(tot.get("cache_write_input_tokens") or 0)
                        rs = int(tot.get("reasoning_output_tokens") or 0)
                        uncached_inp = max(0, inp - cr)
                        cur_sum = uncached_inp + out + cr + cw

                        if cur_sum > prev_total_sum:
                            delta_inp = max(0, uncached_inp - max_totals["input"])
                            delta_out = max(0, out - max_totals["output"])
                            delta_cr = max(0, cr - max_totals["cache_read"])
                            delta_cw = max(0, cw - max_totals["cache_write"])
                            delta_rs = max(0, rs - max_totals["reasoning"])
                            prev_total_sum = cur_sum

                            calc = self.pricing.calculate(
                                session_model,
                                input_tokens=delta_inp,
                                output_tokens=delta_out,
                                cache_read_tokens=delta_cr,
                                cache_write_tokens=delta_cw,
                                reasoning_tokens=delta_rs,
                                context_tokens=last_ctx,
                                event_timestamp=ts,
                            )
                            src_id = f"tok:{jf.name}:{offset}"
                            events.append(
                                UsageEvent(
                                    id=_stable_id(self.id, src_id),
                                    agentId=self.id,
                                    provider=calc.provider if session_model else "openai",
                                    model=session_model,
                                    sessionId=sess_id,
                                    parentSessionId=parent_sess_id,
                                    projectId=project_id,
                                    timestamp=ts,
                                    durationMs=None,
                                    eventType="model_request",
                                    tokens=TokenBreakdown(
                                        input=delta_inp,
                                        output=delta_out,
                                        cacheRead=delta_cr,
                                        cacheWrite=delta_cw,
                                        reasoning=delta_rs,
                                    ),
                                    cost=CostBreakdown(
                                        actualUsd=None,
                                        estimatedUsd=calc.estimated_usd,
                                        pricingVersion=calc.pricing_version,
                                    ),
                                    status="ok",
                                    sourceRecordId=src_id,
                                    sourceSchemaVersion="codex-jsonl-v1",
                                    measurement="observed",
                                    metadata={
                                        "projectLabel": project_label,
                                        "mode": session_mode,
                                        "effort": effort,
                                        "contextSizeTokens": last_ctx,
                                        "costCalculation": calc.to_metadata(),
                                        "provenance": "codex.token_count.delta",
                                    },
                                )
                            )

                        max_totals["input"] = max(max_totals["input"], uncached_inp)
                        max_totals["output"] = max(max_totals["output"], out)
                        max_totals["cache_read"] = max(max_totals["cache_read"], cr)
                        max_totals["cache_write"] = max(max_totals["cache_write"], cw)
                        max_totals["reasoning"] = max(max_totals["reasoning"], rs)
                    elif et in ("context_compacted", "thread_rolled_back"):
                        src_id = f"{et}:{jf.name}:{offset}"
                        events.append(
                            UsageEvent(
                                id=_stable_id(self.id, src_id),
                                agentId=self.id,
                                provider="openai",
                                model=session_model,
                                sessionId=sess_id,
                                parentSessionId=parent_sess_id,
                                projectId=project_id,
                                timestamp=ts,
                                durationMs=None,
                                eventType="context_compaction",
                                status="ok",
                                sourceRecordId=src_id,
                                sourceSchemaVersion="codex-jsonl-v1",
                                measurement="observed",
                                metadata={"projectLabel": project_label, "provenance": f"codex.{et}"},
                            )
                        )
                elif t not in ("event_msg", "response_item", "turn_context", "session_meta"):
                    unsupported += 1

            updated_cp.state = {
                "max_totals": max_totals,
                "prev_total_sum": prev_total_sum,
                "session_model": session_model,
                "project_id": project_id,
                "project_label": project_label,
                "session_mode": session_mode,
                "effort": effort,
            }
            new_files_cp[f_key] = updated_cp

        # Import historical threads from state_*.sqlite whose rollout JSONL is no longer on disk
        scanned_names = {jf.name for jf in dedup_files}
        for dbp in sqlite_dbs:
            files_examined += 1
            st = dbp.stat()
            prev_db = new_files_cp.get(str(dbp))
            if prev_db and prev_db.mtime_ns == st.st_mtime_ns and prev_db.size == st.st_size:
                continue
            for tid, rec in threads_by_id.items():
                rp_str = str(rec.get("rollout_path") or "")
                rp_name = Path(rp_str).name if rp_str else ""
                if rp_name and rp_name in scanned_names:
                    continue
                ts = parse_timestamp_iso(rec.get("created_at") or rec.get("updated_at"))
                if not ts:
                    continue
                cwd = rec.get("cwd")
                proj_id = hash_project_id(str(cwd)) if cwd else None
                proj_lbl = safe_project_label(str(cwd)) if cwd else None
                if proj_id and proj_id in opts.excluded_project_ids:
                    continue
                sess_id = f"codex_{Path(rp_str).stem}" if rp_str else f"codex_{tid}"
                parent_sid: Optional[str] = None
                parent_thread_ids = parent_edges.get(tid, set())
                if len(parent_thread_ids) == 1:
                    ptid = next(iter(parent_thread_ids))
                    pt_rec = threads_by_id.get(ptid)
                    if pt_rec and pt_rec.get("rollout_path"):
                        parent_rollout_name = str(Path(str(pt_rec["rollout_path"])).name)
                        if parent_rollout_name not in ambiguous_rollouts:
                            parent_sid = f"codex_{Path(str(pt_rec['rollout_path'])).stem}"
                    elif pt_rec:
                        parent_sid = f"codex_{ptid}"
                raw_m = rec.get("model")
                m_clean = sanitize_model_label(str(raw_m)) if raw_m else None
                prov = str(rec.get("model_provider") or (self.pricing.classify_provider(m_clean) if m_clean else "openai"))
                src_id = f"sqlite_thread:{tid}"
                events.append(
                    UsageEvent(
                        id=_stable_id(self.id, src_id),
                        agentId=self.id,
                        provider=prov,
                        model=m_clean,
                        sessionId=sess_id,
                        parentSessionId=parent_sid,
                        projectId=proj_id,
                        timestamp=ts,
                        durationMs=None,
                        eventType="session_start",
                        status="summary_only",
                        sourceRecordId=src_id,
                        sourceSchemaVersion="codex-sqlite-v1",
                        measurement="observed",
                        metadata={
                            "projectLabel": proj_lbl,
                            "rawModel": raw_m,
                            "archived": bool(rec.get("archived")),
                            "totalTokensSummaryOnly": int(rec.get("tokens_used") or 0),
                            "tokenBreakdownUnavailable": True,
                            "rolloutMissingOnDisk": True,
                            "cliVersion": rec.get("cli_version"),
                            "provenance": "codex.state_5.threads",
                        },
                    )
                )
            new_files_cp[str(dbp)] = FileCheckpoint(
                path=str(dbp), inode=st.st_ino, size=st.st_size, mtime_ns=st.st_mtime_ns, byte_offset=st.st_size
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
            message=f"Found {len(found)} Codex CLI installation(s)" if found else "No ~/.codex directory detected",
            checkedAt=now_utc_iso(),
        )

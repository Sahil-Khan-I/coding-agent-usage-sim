"""Adapters for Hermes, Pi, VS Code extensions (Cline, Roo Code, Kilo Code, Continue, Copilot), Windsurf, Aider, Amazon Q, Antigravity, OpenClaw, Amp, and Kimi Code."""

from __future__ import annotations

import hashlib
import os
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
    safe_json_load,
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


def _vscode_global_storage_dirs(ctx: DiscoveryContext) -> list[Path]:
    appdata = ctx.env.get("APPDATA") or os.environ.get("APPDATA", "")
    candidates = [
        ctx.home / "Library" / "Application Support" / "Code" / "User" / "globalStorage",
        ctx.home / ".config" / "Code" / "User" / "globalStorage",
        ctx.home / ".vscode-server" / "data" / "User" / "globalStorage",
    ]
    if appdata:
        candidates.append(Path(appdata) / "Code" / "User" / "globalStorage")
    return [p for p in candidates if p.exists()]


class HermesAdapter:
    id = "hermes"
    name = "Hermes"
    version = "1.0.0"

    def __init__(self, pricing: Optional[PricingRegistry] = None):
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        root = ctx.home / ".hermes"
        if not root.exists():
            return []
        dbs = []
        if (root / "state.db").exists():
            dbs.append(str(root / "state.db"))
        prof = root / "profiles"
        if prof.exists():
            for p in prof.iterdir():
                if p.is_dir() and (p / "state.db").exists():
                    dbs.append(str(p / "state.db"))
        return [
            AgentInstallation(
                id="hermes:local",
                agentId=self.id,
                name=self.name,
                rootPath=str(root),
                dataPaths=dbs or [str(root)],
                platform=ctx.os_name,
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
            actualCost="supported",
            quotaInformation="unavailable",
            liveMonitoring="partial",
            historicalImport="supported",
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
        seen_sessions: set[str] = set()

        for dp in installation.data_paths:
            db = Path(dp)
            if not db.is_file():
                continue
            files_examined += 1
            st = db.stat()
            prev = new_files_cp.get(str(db))
            if prev and prev.mtime_ns == st.st_mtime_ns and prev.size == st.st_size:
                continue
            con = open_sqlite_readonly(db)
            if not con:
                continue
            try:
                cur = con.cursor()
                tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "sessions" in tables:
                    cols = {r[1] for r in cur.execute("PRAGMA table_info(sessions)").fetchall()}
                    want = [
                        "id", "model", "started_at", "last_activity_at", "input_tokens",
                        "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens",
                        "estimated_cost_usd", "actual_cost_usd", "cwd",
                    ]
                    sel = [c if c in cols else f"NULL AS {c}" for c in want]
                    for row in cur.execute(f"SELECT {', '.join(sel)} FROM sessions"):
                        sid, model_r, started_at, last_act, inp, out, cr, cw, rs, est_c, act_c, cwd = row
                        sid_s = f"hermes_{sid}"
                        if sid_s in seen_sessions:
                            continue
                        seen_sessions.add(sid_s)
                        ts = parse_timestamp_iso(last_act or started_at) or file_mtime_iso(db) or now_utc_iso()
                        proj_id = hash_project_id(str(cwd)) if cwd else None
                        if proj_id and proj_id in opts.excluded_project_ids:
                            continue
                        model = sanitize_model_label(str(model_r or ""))
                        inp_i = int(inp) if inp is not None else None
                        out_i = int(out) if out is not None else None
                        cr_i = int(cr) if cr is not None else None
                        cw_i = int(cw) if cw is not None else None
                        rs_i = int(rs) if rs is not None else None
                        act_f = float(act_c) if act_c is not None else None
                        est_f = float(est_c) if est_c is not None else None
                        p_ver = None
                        if est_f is None and any(x is not None for x in (inp_i, out_i)):
                            est_f, p_ver, _ = self.pricing.estimate_usd(
                                model,
                                input_tokens=inp_i or 0,
                                output_tokens=out_i or 0,
                                cache_read_tokens=cr_i or 0,
                                cache_write_tokens=cw_i or 0,
                                reasoning_tokens=rs_i or 0,
                            )
                        src_id = f"sess:{sid}"
                        events.append(
                            UsageEvent(
                                id=_stable_id(self.id, src_id),
                                agentId=self.id,
                                provider=self.pricing.classify_provider(model) if model else None,
                                model=model,
                                sessionId=sid_s,
                                projectId=proj_id,
                                timestamp=ts,
                                eventType="model_request",
                                tokens=TokenBreakdown(
                                    input=inp_i,
                                    output=out_i,
                                    cacheRead=cr_i,
                                    cacheWrite=cw_i,
                                    reasoning=rs_i,
                                ),
                                cost=CostBreakdown(actualUsd=act_f, estimatedUsd=est_f, pricingVersion=p_ver),
                                status="ok",
                                sourceRecordId=src_id,
                                sourceSchemaVersion="hermes-state-db-v1",
                                measurement="observed",
                                metadata={"projectLabel": safe_project_label(cwd), "provenance": "hermes.sessions"},
                            )
                        )
            finally:
                con.close()
            new_files_cp[str(db)] = FileCheckpoint(
                path=str(db), inode=st.st_ino, size=st.st_size, mtime_ns=st.st_mtime_ns, byte_offset=st.st_size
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
            message=f"Found {len(found)} Hermes installation(s)" if found else "No ~/.hermes directory detected",
            checkedAt=now_utc_iso(),
        )


class PiAdapter:
    id = "pi"
    name = "Pi Agent"
    version = "1.0.0"

    def __init__(self, pricing: Optional[PricingRegistry] = None):
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        roots = [ctx.home / ".pi", ctx.home / ".config" / "pi", ctx.home / ".local" / "share" / "pi"]
        existing = [r for r in roots if r.exists()]
        if not existing:
            return []
        return [
            AgentInstallation(
                id="pi:local",
                agentId=self.id,
                name=self.name,
                rootPath=str(existing[0]),
                dataPaths=[str(r) for r in existing],
                platform=ctx.os_name,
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
            actualCost="partial",
            quotaInformation="unavailable",
            liveMonitoring="supported",
            historicalImport="supported",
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

        files: list[Path] = []
        for dp in installation.data_paths:
            sdir = Path(dp) / "agent" / "sessions"
            if sdir.exists():
                files.extend(sdir.rglob("*.jsonl"))

        for jf in sorted(files, key=str):
            files_examined += 1
            f_key = str(jf)
            rec_iter, updated_cp, stats = stream_jsonl_incremental(jf, new_files_cp.get(f_key))
            corrupted += stats["corrupted"]
            sess_id = f"pi_{jf.stem}"
            proj_id: Optional[str] = updated_cp.state.get("project_id")
            proj_lbl: Optional[str] = updated_cp.state.get("project_label")
            fallback_ts = file_mtime_iso(jf) or now_utc_iso()

            for offset, obj in rec_iter:
                ts = parse_timestamp_iso(obj.get("timestamp")) or fallback_ts
                t = obj.get("type")
                if t == "session" and obj.get("cwd"):
                    proj_id = hash_project_id(str(obj["cwd"]))
                    proj_lbl = safe_project_label(str(obj["cwd"]))
                    if proj_id in opts.excluded_project_ids:
                        break
                elif t == "message" and isinstance(obj.get("message"), dict):
                    m = obj["message"]
                    role = m.get("role")
                    if role == "assistant":
                        model = sanitize_model_label(str(m.get("model") or ""))
                        usage = m.get("usage")
                        inp = out = cr = cw = rs = None
                        act_usd = est_usd = p_ver = None
                        if isinstance(usage, dict):
                            inp = int(usage.get("input") or 0)
                            out = int(usage.get("output") or 0)
                            cr = int(usage.get("cacheRead") or 0)
                            cw = int(usage.get("cacheWrite") or 0)
                            rs = int(usage.get("reasoning") or 0)
                            c_obj = usage.get("cost")
                            if isinstance(c_obj, dict) and c_obj.get("total"):
                                act_usd = float(c_obj["total"])
                            elif isinstance(c_obj, (int, float)) and c_obj > 0:
                                act_usd = float(c_obj)
                            est_usd, p_ver, _ = self.pricing.estimate_usd(
                                model,
                                input_tokens=inp,
                                output_tokens=out,
                                cache_read_tokens=cr,
                                cache_write_tokens=cw,
                                reasoning_tokens=rs,
                            )
                        src_id = f"{jf.name}:{offset}:assistant"
                        events.append(
                            UsageEvent(
                                id=_stable_id(self.id, src_id),
                                agentId=self.id,
                                provider=self.pricing.classify_provider(model) if model else None,
                                model=model,
                                sessionId=sess_id,
                                projectId=proj_id,
                                timestamp=ts,
                                eventType="model_request",
                                tokens=TokenBreakdown(input=inp, output=out, cacheRead=cr, cacheWrite=cw, reasoning=rs),
                                cost=CostBreakdown(actualUsd=act_usd, estimatedUsd=est_usd, pricingVersion=p_ver),
                                status="ok",
                                sourceRecordId=src_id,
                                sourceSchemaVersion="pi-jsonl-v1",
                                measurement="observed",
                                metadata={"projectLabel": proj_lbl, "provenance": "pi.message.assistant"},
                            )
                        )
                        content = m.get("content")
                        if isinstance(content, list):
                            for tidx, blk in enumerate(content):
                                if isinstance(blk, dict) and blk.get("type") in ("toolCall", "tool_use"):
                                    tname = str(blk.get("name") or "unknown")
                                    cat = classify_tool(tname)
                                    t_src = f"{jf.name}:{offset}:tool:{tidx}"
                                    events.append(
                                        UsageEvent(
                                            id=_stable_id(self.id, t_src),
                                            agentId=self.id,
                                            provider=self.pricing.classify_provider(model) if model else None,
                                            model=model,
                                            sessionId=sess_id,
                                            projectId=proj_id,
                                            timestamp=ts,
                                            eventType=tool_category_to_event_type(cat),  # type: ignore[arg-type]
                                            status="ok",
                                            sourceRecordId=t_src,
                                            sourceSchemaVersion="pi-jsonl-v1",
                                            measurement="observed",
                                            metadata={"projectLabel": proj_lbl, "toolName": tname, "toolCategory": cat},
                                        )
                                    )
            updated_cp.state = {"project_id": proj_id, "project_label": proj_lbl}
            new_files_cp[f_key] = updated_cp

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
            message=f"Found {len(found)} Pi installation(s)" if found else "No ~/.pi directory detected",
            checkedAt=now_utc_iso(),
        )


class _VSCodeTaskExtensionAdapter:
    """Shared base for VS Code extension task-directory agents (Cline, Roo Code, Kilo Code)."""

    id: str
    name: str
    ext_id: str
    version = "1.0.0"

    def __init__(self, pricing: Optional[PricingRegistry] = None):
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        paths: list[str] = []
        for gs in _vscode_global_storage_dirs(ctx):
            ext = gs / self.ext_id
            if ext.exists():
                paths.append(str(ext))
        if not paths:
            return []
        return [
            AgentInstallation(
                id=f"{self.id}:local",
                agentId=self.id,
                name=self.name,
                rootPath=paths[0],
                dataPaths=paths,
                platform=ctx.os_name,
            )
        ]

    def capabilities(self, installation: AgentInstallation) -> AgentCapabilities:
        return AgentCapabilities(
            installationDiscovery="supported",
            sessionHistory="supported",
            inputTokens="partial",
            outputTokens="partial",
            cachedTokens="partial",
            reasoningTokens="unavailable",
            toolCalls="unavailable",
            modelIdentification="partial",
            projectIdentification="unavailable",
            actualCost="partial",
            quotaInformation="unavailable",
            liveMonitoring="partial",
            historicalImport="supported",
            notes=[f"Reads {self.name} task directories and api_conversation_history/ui_messages metadata when present."],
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
            tasks_dir = Path(dp) / "tasks"
            if not tasks_dir.exists():
                continue
            for entry in sorted(tasks_dir.iterdir(), key=str):
                files_examined += 1
                if entry.is_dir():
                    ui_msgs = entry / "ui_messages.json"
                    target = ui_msgs if ui_msgs.exists() else entry
                else:
                    target = entry
                st = target.stat()
                f_key = str(target)
                prev = new_files_cp.get(f_key)
                if prev and prev.mtime_ns == st.st_mtime_ns and prev.size == st.st_size:
                    continue
                ts = file_mtime_iso(target) or now_utc_iso()
                sess_id = f"{self.id}_{entry.stem}"
                inp = out = cr = cw = None
                act_cost = None
                if target.is_file() and target.suffix == ".json":
                    data = safe_json_load(target)
                    if isinstance(data, list):
                        for idx, item in enumerate(data):
                            if not isinstance(item, dict):
                                continue
                            if item.get("say") == "api_req_started" and isinstance(item.get("text"), str):
                                try:
                                    import json
                                    info = json.loads(item["text"])
                                except Exception:
                                    info = None
                                if isinstance(info, dict):
                                    inp = (inp or 0) + int(info.get("tokensIn") or 0)
                                    out = (out or 0) + int(info.get("tokensOut") or 0)
                                    cr = (cr or 0) + int(info.get("cacheReads") or 0)
                                    cw = (cw or 0) + int(info.get("cacheWrites") or 0)
                                    if info.get("cost") is not None:
                                        act_cost = (act_cost or 0.0) + float(info["cost"])
                                    mts = parse_timestamp_iso(item.get("ts")) or ts
                                    src_id = f"task:{entry.stem}:req:{idx}"
                                    events.append(
                                        UsageEvent(
                                            id=_stable_id(self.id, src_id),
                                            agentId=self.id,
                                            sessionId=sess_id,
                                            timestamp=mts,
                                            eventType="model_request",
                                            tokens=TokenBreakdown(
                                                input=int(info.get("tokensIn") or 0),
                                                output=int(info.get("tokensOut") or 0),
                                                cacheRead=int(info.get("cacheReads") or 0),
                                                cacheWrite=int(info.get("cacheWrites") or 0),
                                            ),
                                            cost=CostBreakdown(
                                                actualUsd=float(info["cost"]) if info.get("cost") is not None else None,
                                            ),
                                            status="ok",
                                            sourceRecordId=src_id,
                                            sourceSchemaVersion="vscode-task-v1",
                                            measurement="observed",
                                            metadata={"provenance": f"{self.id}.api_req_started"},
                                        )
                                    )
                if not events or all(e.session_id != sess_id for e in events):
                    src_id = f"task:{entry.stem}"
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            sessionId=sess_id,
                            timestamp=ts,
                            eventType="session_start",
                            status="metadata_only",
                            sourceRecordId=src_id,
                            sourceSchemaVersion="vscode-task-v1",
                            measurement="observed",
                            metadata={"provenance": f"{self.id}.task_entry"},
                        )
                    )
                new_files_cp[f_key] = FileCheckpoint(
                    path=f_key, inode=st.st_ino, size=st.st_size, mtime_ns=st.st_mtime_ns, byte_offset=st.st_size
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
            message=f"Found {len(found)} {self.name} installation(s)" if found else f"No {self.name} storage detected",
            checkedAt=now_utc_iso(),
        )


class ClineAdapter(_VSCodeTaskExtensionAdapter):
    id = "cline"
    name = "Cline"
    ext_id = "saoudrizwan.claude-dev"


class RooCodeAdapter(_VSCodeTaskExtensionAdapter):
    id = "roo_code"
    name = "Roo Code"
    ext_id = "rooveterinaryinc.roo-cline"


class KiloCodeAdapter(_VSCodeTaskExtensionAdapter):
    id = "kilo_code"
    name = "Kilo Code"
    ext_id = "kilocode.kilo-code"


class ContinueAdapter:
    id = "continue"
    name = "Continue"
    version = "1.0.0"

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        root = ctx.home / ".continue"
        if not root.exists():
            return []
        return [
            AgentInstallation(
                id="continue:local",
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
            sessionHistory="partial",
            inputTokens="unavailable",
            outputTokens="unavailable",
            cachedTokens="unavailable",
            reasoningTokens="unavailable",
            toolCalls="unavailable",
            modelIdentification="partial",
            projectIdentification="partial",
            actualCost="unavailable",
            quotaInformation="unavailable",
            liveMonitoring="partial",
            historicalImport="partial",
            notes=["Reads ~/.continue/sessions/*.json metadata when present."],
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
            sdir = Path(dp) / "sessions"
            if not sdir.exists():
                continue
            for jf in sorted(sdir.glob("*.json"), key=str):
                if jf.name == "sessions.json":
                    continue
                files_examined += 1
                st = jf.stat()
                prev = new_files_cp.get(str(jf))
                if prev and prev.mtime_ns == st.st_mtime_ns and prev.size == st.st_size:
                    continue
                obj = safe_json_load(jf)
                ts = file_mtime_iso(jf) or now_utc_iso()
                proj = None
                if isinstance(obj, dict) and obj.get("workspaceDirectory"):
                    proj = hash_project_id(str(obj["workspaceDirectory"]))
                src_id = f"sess:{jf.stem}"
                events.append(
                    UsageEvent(
                        id=_stable_id(self.id, src_id),
                        agentId=self.id,
                        sessionId=f"continue_{jf.stem}",
                        projectId=proj,
                        timestamp=ts,
                        eventType="session_start",
                        status="metadata_only",
                        sourceRecordId=src_id,
                        sourceSchemaVersion="continue-session-v1",
                        measurement="observed",
                        metadata={"provenance": "continue.sessions"},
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
            message="Found ~/.continue" if found else "No ~/.continue directory detected",
            checkedAt=now_utc_iso(),
        )


class SimpleMetadataAdapter:
    """Configurable metadata adapter for agents exposing session files or config presence."""

    def __init__(
        self,
        agent_id: str,
        name: str,
        rel_roots: list[str],
        session_globs: list[str],
        has_sessions: bool = True,
        note: str = "",
    ):
        self.id = agent_id
        self.name = name
        self.version = "1.0.0"
        self.rel_roots = rel_roots
        self.session_globs = session_globs
        self.has_sessions = has_sessions
        self.note = note

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        existing = [ctx.home / r for r in self.rel_roots if (ctx.home / r).exists()]
        if not existing:
            return []
        return [
            AgentInstallation(
                id=f"{self.id}:local",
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
            sessionHistory="partial" if self.has_sessions else "unavailable",
            inputTokens="unavailable",
            outputTokens="unavailable",
            cachedTokens="unavailable",
            reasoningTokens="unavailable",
            toolCalls="unavailable",
            modelIdentification="unavailable",
            projectIdentification="unavailable",
            actualCost="unavailable",
            quotaInformation="unavailable",
            liveMonitoring="unavailable",
            historicalImport="partial" if self.has_sessions else "unavailable",
            notes=[self.note] if self.note else [],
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
        if not self.has_sessions:
            return ScanResult(
                events=[],
                checkpoint=ScanCheckpoint(agentId=self.id, files=new_files_cp, updatedAt=now_utc_iso()),
            )
        for dp in installation.data_paths:
            base = Path(dp)
            for pat in self.session_globs:
                for p in sorted(base.glob(pat), key=str):
                    if not p.is_file():
                        continue
                    files_examined += 1
                    st = p.stat()
                    prev = new_files_cp.get(str(p))
                    if prev and prev.mtime_ns == st.st_mtime_ns and prev.size == st.st_size:
                        continue
                    ts = file_mtime_iso(p) or now_utc_iso()
                    src_id = f"meta:{p.name}"
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            sessionId=f"{self.id}_{p.stem}",
                            timestamp=ts,
                            eventType="session_start",
                            status="metadata_only",
                            sourceRecordId=src_id,
                            sourceSchemaVersion=f"{self.id}-meta-v1",
                            measurement="observed",
                            metadata={"provenance": f"{self.id}.session_file"},
                        )
                    )
                    new_files_cp[str(p)] = FileCheckpoint(
                        path=str(p), inode=st.st_ino, size=st.st_size, mtime_ns=st.st_mtime_ns, byte_offset=st.st_size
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
            message=f"Found {self.name}" if found else f"No {self.name} directory detected",
            checkedAt=now_utc_iso(),
        )


class AntigravityAdapter:
    id = "antigravity"
    name = "Antigravity"
    version = "1.0.0"

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        cli_root = ctx.home / ".gemini" / "antigravity-cli"
        desktop_root = ctx.home / ".gemini" / "antigravity"
        if (cli_root / "conversation_summaries.db").is_file():
            root = cli_root
            label = "Antigravity CLI"
        elif (desktop_root / "conversation_summaries.db").is_file() or desktop_root.exists():
            root = desktop_root
            label = "Antigravity (Desktop)"
        elif cli_root.exists():
            root = cli_root
            label = "Antigravity CLI"
        else:
            return []
        return [
            AgentInstallation(
                id="antigravity:local",
                agentId=self.id,
                name=label,
                rootPath=str(root),
                dataPaths=[str(root)],
                platform=ctx.os_name,
            )
        ]

    def capabilities(self, installation: AgentInstallation) -> AgentCapabilities:
        return AgentCapabilities(
            installationDiscovery="supported",
            sessionHistory="partial",
            inputTokens="unavailable",
            outputTokens="unavailable",
            cachedTokens="unavailable",
            reasoningTokens="unavailable",
            toolCalls="unavailable",
            modelIdentification="unavailable",
            projectIdentification="partial",
            actualCost="unavailable",
            quotaInformation="unavailable",
            liveMonitoring="partial",
            historicalImport="partial",
            notes=["Reads conversation_summaries.db session counts, step counts, and project_id metadata without token logs."],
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
        for dp in installation.data_paths:
            db = Path(dp) / "conversation_summaries.db"
            if not db.exists():
                continue
            files_examined += 1
            st = db.stat()
            prev = new_files_cp.get(str(db))
            if prev and prev.mtime_ns == st.st_mtime_ns and prev.size == st.st_size:
                continue
            con = open_sqlite_readonly(db)
            if con:
                try:
                    cur = con.cursor()
                    for idx, row in enumerate(cur.execute("SELECT last_modified_time, step_count, project_id FROM conversation_summaries")):
                        ts = parse_timestamp_iso(row[0])
                        if not ts:
                            continue
                        proj_id = hash_project_id(str(row[2])) if row[2] else None
                        if proj_id and proj_id in opts.excluded_project_ids:
                            continue
                        src_id = f"ag:{idx}:{row[0]}"
                        events.append(
                            UsageEvent(
                                id=_stable_id(self.id, src_id),
                                agentId=self.id,
                                sessionId=f"ag_{idx}_{ts[:10]}",
                                projectId=proj_id,
                                timestamp=ts,
                                eventType="session_start",
                                status="metadata_only",
                                sourceRecordId=src_id,
                                sourceSchemaVersion="antigravity-db-v1",
                                measurement="observed",
                                metadata={"stepCount": int(row[1] or 0), "provenance": "antigravity.conversation_summaries"},
                            )
                        )
                except Exception:
                    pass
                finally:
                    con.close()
            new_files_cp[str(db)] = FileCheckpoint(
                path=str(db), inode=st.st_ino, size=st.st_size, mtime_ns=st.st_mtime_ns, byte_offset=st.st_size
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
            message=f"Found {found[0].name}" if found else "No Antigravity database detected",
            checkedAt=now_utc_iso(),
        )

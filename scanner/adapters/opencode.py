"""OpenCode adapter (~/.local/share/opencode/opencode.db, storage.db, storage/session/*.json)."""

from __future__ import annotations

import hashlib
import json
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
from scanner.parsers.readers import file_mtime_iso, open_sqlite_readonly, parse_timestamp_iso, safe_json_load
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


class OpenCodeAdapter:
    id = "opencode"
    name = "OpenCode"
    version = "2.0.0"

    def __init__(self, pricing: Optional[PricingRegistry] = None):
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        env_data = ctx.env.get("OPENCODE_DATA_DIR") or os.environ.get("OPENCODE_DATA_DIR")
        xdg_data = ctx.env.get("XDG_DATA_HOME") or os.environ.get("XDG_DATA_HOME")
        candidates: list[Path] = []
        if env_data:
            p = Path(env_data).expanduser()
            if p.exists():
                candidates.append(p)
        if xdg_data:
            p = Path(xdg_data).expanduser() / "opencode"
            if p.exists() and p not in candidates:
                candidates.append(p)
        for p in (ctx.home / ".local" / "share" / "opencode", ctx.home / ".config" / "opencode"):
            if p.exists() and p not in candidates:
                candidates.append(p)
        for d in ctx.custom_dirs:
            if ((d / "opencode.db").exists() or (d / "storage.db").exists() or d.name == "opencode") and d not in candidates:
                candidates.append(d)

        if not candidates:
            return []
        paths = [str(p) for p in candidates]
        return [
            AgentInstallation(
                id="opencode:local",
                agentId=self.id,
                name=self.name,
                rootPath=paths[0],
                dataPaths=paths,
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
            actualCost="partial",
            quotaInformation="unavailable",
            liveMonitoring="supported",
            historicalImport="supported",
            notes=[
                "Reads OpenCode SQLite session, message, and part tables (including modelID, providerID, and token breakdowns) as well as legacy JSON storage."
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
        events: list[UsageEvent] = []
        files_examined = 0

        for dp in installation.data_paths:
            base = Path(dp)
            for db_name in ("opencode.db", "storage.db"):
                db = base / db_name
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
                        tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                        sess_projects: dict[str, tuple[Optional[str], Optional[str]]] = {}
                        if "session" in tables:
                            cols = {r[1] for r in cur.execute("PRAGMA table_info(session)").fetchall()}
                            sel_cols = ["id" if "id" in cols else "rowid"]
                            for c in ("directory", "time_created", "time_updated", "parent_id", "model", "version"):
                                sel_cols.append(c if c in cols else "NULL")
                            for idx, row in enumerate(cur.execute(f"SELECT {', '.join(sel_cols)} FROM session")):
                                raw_sid, directory, t_created, t_updated, parent_id, model_raw, ver = row
                                ts = parse_timestamp_iso(t_created or t_updated)
                                if not ts:
                                    continue
                                sid = f"opencode_{raw_sid}" if raw_sid is not None else f"opencode_{idx}"
                                psid = f"opencode_{parent_id}" if parent_id else None
                                proj_id = hash_project_id(str(directory)) if directory else None
                                proj_lbl = safe_project_label(str(directory)) if directory else None
                                if proj_id and proj_id in opts.excluded_project_ids:
                                    continue
                                if raw_sid is not None:
                                    sess_projects[str(raw_sid)] = (proj_id, proj_lbl)
                                sess_model: Optional[str] = None
                                if isinstance(model_raw, str) and model_raw.strip():
                                    try:
                                        mo = json.loads(model_raw)
                                        if isinstance(mo, dict):
                                            sess_model = sanitize_model_label(str(mo.get("id") or mo.get("modelID") or ""))
                                    except Exception:
                                        sess_model = sanitize_model_label(model_raw)
                                src_id = f"{db_name}:{sid}"
                                events.append(
                                    UsageEvent(
                                        id=_stable_id(self.id, src_id),
                                        agentId=self.id,
                                        provider=self.pricing.classify_provider(sess_model) if sess_model else None,
                                        model=sess_model,
                                        sessionId=sid,
                                        parentSessionId=psid,
                                        projectId=proj_id,
                                        timestamp=ts,
                                        eventType="session_start",
                                        status="ok",
                                        sourceRecordId=src_id,
                                        sourceSchemaVersion="opencode-db-v2",
                                        measurement="observed",
                                        metadata={
                                            "projectLabel": proj_lbl,
                                            "opencodeVersion": ver,
                                            "provenance": f"opencode.{db_name}.session",
                                        },
                                    )
                                )

                        if "message" in tables:
                            for msg_id, raw_sid, t_created, t_updated, data_raw in cur.execute(
                                "SELECT id, session_id, time_created, time_updated, data FROM message"
                            ):
                                try:
                                    data = json.loads(data_raw) if isinstance(data_raw, str) else {}
                                except Exception:
                                    continue
                                if not isinstance(data, dict):
                                    continue
                                role = data.get("role")
                                sid = f"opencode_{raw_sid}"
                                proj_id, proj_lbl = sess_projects.get(str(raw_sid), (None, None))
                                path_obj = data.get("path")
                                if not proj_id and isinstance(path_obj, dict) and path_obj.get("cwd"):
                                    proj_id = hash_project_id(str(path_obj["cwd"]))
                                    proj_lbl = safe_project_label(str(path_obj["cwd"]))
                                if proj_id and proj_id in opts.excluded_project_ids:
                                    continue

                                t_info = data.get("time") if isinstance(data.get("time"), dict) else {}
                                ts = parse_timestamp_iso(t_info.get("completed") or t_info.get("created") or t_updated or t_created)
                                if not ts:
                                    continue

                                model_id_raw = str(data.get("modelID") or (data.get("model") or {}).get("modelID") if isinstance(data.get("model"), dict) else data.get("modelID") or "")
                                provider_raw = str(data.get("providerID") or (data.get("model") or {}).get("providerID") if isinstance(data.get("model"), dict) else data.get("providerID") or "")
                                model = sanitize_model_label(model_id_raw)

                                if role == "user":
                                    src_id = f"{db_name}:msg:{msg_id}"
                                    events.append(
                                        UsageEvent(
                                            id=_stable_id(self.id, src_id),
                                            agentId=self.id,
                                            provider=provider_raw.lower() or (self.pricing.classify_provider(model) if model else None),
                                            model=model,
                                            sessionId=sid,
                                            projectId=proj_id,
                                            timestamp=ts,
                                            eventType="model_request",
                                            status="user_turn",
                                            sourceRecordId=src_id,
                                            sourceSchemaVersion="opencode-db-v2",
                                            measurement="observed",
                                            metadata={"projectLabel": proj_lbl, "provenance": f"opencode.{db_name}.message.user"},
                                        )
                                    )
                                elif role == "assistant":
                                    toks = data.get("tokens")
                                    inp = out = cr = cw = rs = 0
                                    has_tok = False
                                    if isinstance(toks, dict):
                                        inp = int(toks.get("input") or 0)
                                        out = int(toks.get("output") or 0)
                                        rs = int(toks.get("reasoning") or 0)
                                        cache = toks.get("cache") if isinstance(toks.get("cache"), dict) else {}
                                        cr = int(cache.get("read") or 0)
                                        cw = int(cache.get("write") or 0)
                                        has_tok = (inp + out + cr + cw + rs) > 0

                                    dur_ms = None
                                    if t_info.get("completed") and t_info.get("created"):
                                        try:
                                            dur_ms = max(0, int(t_info["completed"]) - int(t_info["created"]))
                                        except (TypeError, ValueError):
                                            pass

                                    is_local_prov = provider_raw.lower() in ("ollama", "lmstudio", "llamacpp", "vllm", "local")
                                    if is_local_prov:
                                        est_usd: Optional[float] = 0.0
                                        p_ver: Optional[str] = self.pricing.version
                                        calc_meta: dict[str, Any] = {
                                            "provider": "local",
                                            "pricingConfidence": "exact",
                                            "billingMode": "local",
                                            "formula": "Local inference ($0.00)",
                                        }
                                        prov_out = "local"
                                    else:
                                        calc = self.pricing.calculate(
                                            model,
                                            input_tokens=inp,
                                            output_tokens=out,
                                            cache_read_tokens=cr,
                                            cache_write_tokens=cw,
                                            reasoning_tokens=rs,
                                            context_tokens=inp + cr + cw,
                                            event_timestamp=ts,
                                        )
                                        est_usd = calc.estimated_usd if has_tok else None
                                        p_ver = calc.pricing_version
                                        calc_meta = calc.to_metadata()
                                        prov_out = provider_raw.lower() or calc.provider

                                    src_id = f"{db_name}:msg:{msg_id}"
                                    events.append(
                                        UsageEvent(
                                            id=_stable_id(self.id, src_id),
                                            agentId=self.id,
                                            provider=prov_out,
                                            model=model,
                                            sessionId=sid,
                                            projectId=proj_id,
                                            timestamp=ts,
                                            durationMs=dur_ms,
                                            eventType="model_request",
                                            tokens=TokenBreakdown(
                                                input=inp if has_tok else None,
                                                output=out if has_tok else None,
                                                cacheRead=cr if has_tok else None,
                                                cacheWrite=cw if has_tok else None,
                                                reasoning=rs if has_tok else None,
                                            ),
                                            cost=CostBreakdown(
                                                actualUsd=float(data["cost"]) if data.get("cost") and float(data["cost"]) > 0 else None,
                                                estimatedUsd=est_usd,
                                                pricingVersion=p_ver,
                                            ),
                                            status="ok",
                                            sourceRecordId=src_id,
                                            sourceSchemaVersion="opencode-db-v2",
                                            measurement="observed",
                                            metadata={
                                                "projectLabel": proj_lbl,
                                                "rawModel": model_id_raw or None,
                                                "rawProvider": provider_raw or None,
                                                "costCalculation": calc_meta,
                                                "provenance": f"opencode.{db_name}.message.assistant",
                                            },
                                        )
                                    )

                        if "part" in tables:
                            for part_id, raw_sid, t_created, data_raw in cur.execute(
                                "SELECT id, session_id, time_created, data FROM part WHERE data LIKE '%\"tool\"%'"
                            ):
                                try:
                                    pdata = json.loads(data_raw) if isinstance(data_raw, str) else {}
                                except Exception:
                                    continue
                                if not isinstance(pdata, dict) or pdata.get("type") != "tool":
                                    continue
                                ts = parse_timestamp_iso(t_created)
                                if not ts:
                                    continue
                                tname = str(pdata.get("tool") or "unknown")
                                cat = classify_tool(tname)
                                ev_type = tool_category_to_event_type(cat)
                                proj_id, proj_lbl = sess_projects.get(str(raw_sid), (None, None))
                                if proj_id and proj_id in opts.excluded_project_ids:
                                    continue
                                src_id = f"{db_name}:part:{part_id}"
                                events.append(
                                    UsageEvent(
                                        id=_stable_id(self.id, src_id),
                                        agentId=self.id,
                                        sessionId=f"opencode_{raw_sid}",
                                        projectId=proj_id,
                                        timestamp=ts,
                                        eventType=ev_type,  # type: ignore[arg-type]
                                        status="ok",
                                        sourceRecordId=src_id,
                                        sourceSchemaVersion="opencode-db-v2",
                                        measurement="observed",
                                        metadata={
                                            "projectLabel": proj_lbl,
                                            "toolName": tname,
                                            "toolCategory": cat,
                                            "provenance": f"opencode.{db_name}.part",
                                        },
                                    )
                                )
                    except Exception:
                        pass
                    finally:
                        con.close()
                new_files_cp[str(db)] = FileCheckpoint(
                    path=str(db), inode=st.st_ino, size=st.st_size, mtime_ns=st.st_mtime_ns, byte_offset=st.st_size
                )

            sess_dir = base / "storage" / "session"
            if sess_dir.exists():
                for jf in sess_dir.rglob("*.json"):
                    files_examined += 1
                    st = jf.stat()
                    prev = new_files_cp.get(str(jf))
                    if prev and prev.mtime_ns == st.st_mtime_ns and prev.size == st.st_size:
                        continue
                    obj = safe_json_load(jf)
                    ts = file_mtime_iso(jf) or now_utc_iso()
                    if isinstance(obj, dict) and obj.get("time"):
                        t_obj = obj["time"]
                        if isinstance(t_obj, dict):
                            ts = parse_timestamp_iso(t_obj.get("updated") or t_obj.get("created")) or ts
                    src_id = f"json:{jf.stem}"
                    events.append(
                        UsageEvent(
                            id=_stable_id(self.id, src_id),
                            agentId=self.id,
                            sessionId=f"opencode_{jf.stem}",
                            timestamp=ts,
                            eventType="session_start",
                            status="metadata_only",
                            sourceRecordId=src_id,
                            sourceSchemaVersion="opencode-json-v1",
                            measurement="observed",
                            metadata={"provenance": "opencode.storage.session"},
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
        c = ctx or DiscoveryContext()
        found = self.discover(c)
        return AdapterHealth(
            agentId=self.id,
            status="healthy" if found else "unavailable",
            message=f"Found {len(found)} OpenCode installation(s)" if found else "No OpenCode data directory detected",
            checkedAt=now_utc_iso(),
        )

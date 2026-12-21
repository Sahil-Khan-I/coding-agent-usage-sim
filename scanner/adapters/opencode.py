"""OpenCode adapter (~/.local/share/opencode/opencode.db, storage.db, storage/session/*.json)."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Optional

from scanner.adapters.base import DiscoveryContext, ScanOptions, ScanResult, now_utc_iso
from scanner.parsers.readers import file_mtime_iso, open_sqlite_readonly, parse_timestamp_iso, safe_json_load
from scanner.pricing import PricingRegistry
from scanner.schemas import (
    AdapterHealth,
    AgentCapabilities,
    AgentInstallation,
    FileCheckpoint,
    ScanCheckpoint,
    UsageEvent,
)


def _stable_id(*parts: str) -> str:
    return "ev_" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


class OpenCodeAdapter:
    id = "opencode"
    name = "OpenCode"
    version = "1.0.0"

    def __init__(self, pricing: Optional[PricingRegistry] = None):
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        data_dir = ctx.home / ".local" / "share" / "opencode"
        cfg_dir = ctx.home / ".config" / "opencode"
        if not data_dir.exists() and not cfg_dir.exists():
            return []
        paths = [str(p) for p in (data_dir, cfg_dir) if p.exists()]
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
            historicalImport="supported",
            notes=["OpenCode SQLite session table and JSON storage provide session history timestamps."],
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
                        if "session" in tables:
                            cols = {r[1] for r in cur.execute("PRAGMA table_info(session)").fetchall()}
                            id_col = "id" if "id" in cols else "rowid"
                            for idx, row in enumerate(cur.execute(f"SELECT {id_col}, time_updated FROM session")):
                                ts = parse_timestamp_iso(row[1])
                                if not ts:
                                    continue
                                sid = f"opencode_{row[0]}" if row[0] is not None else f"opencode_{idx}"
                                src_id = f"{db_name}:{sid}"
                                events.append(
                                    UsageEvent(
                                        id=_stable_id(self.id, src_id),
                                        agentId=self.id,
                                        sessionId=sid,
                                        timestamp=ts,
                                        eventType="session_start",
                                        status="metadata_only",
                                        sourceRecordId=src_id,
                                        sourceSchemaVersion="opencode-db-v1",
                                        measurement="observed",
                                        metadata={"provenance": f"opencode.{db_name}.session"},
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
            message=f"Found {len(found)} OpenCode installation(s)" if found else "No OpenCode directory detected",
            checkedAt=now_utc_iso(),
        )

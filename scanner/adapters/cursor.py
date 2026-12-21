"""Cursor adapter (session & model metadata from ai-code-tracking.db and state.vscdb)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Optional

from scanner.adapters.base import DiscoveryContext, ScanOptions, ScanResult, now_utc_iso
from scanner.parsers.readers import open_sqlite_readonly, parse_timestamp_iso
from scanner.pricing import PricingRegistry
from scanner.schemas import (
    AdapterHealth,
    AgentCapabilities,
    AgentInstallation,
    FileCheckpoint,
    ScanCheckpoint,
    UsageEvent,
)
from scanner.security.guards import sanitize_model_label


def _stable_id(*parts: str) -> str:
    return "ev_" + hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]


class CursorAdapter:
    id = "cursor"
    name = "Cursor"
    version = "1.0.0"

    def __init__(self, pricing: Optional[PricingRegistry] = None):
        self.pricing = pricing or PricingRegistry.load()

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        dot_cursor = ctx.home / ".cursor"
        appdata = ctx.env.get("APPDATA") or os.environ.get("APPDATA", "")
        candidates = [
            ctx.home / "Library" / "Application Support" / "Cursor" / "User",
            ctx.home / ".config" / "Cursor" / "User",
        ]
        if appdata:
            candidates.append(Path(appdata) / "Cursor" / "User")

        user_dir = next((p for p in candidates if p.exists()), None)
        if not dot_cursor.exists() and not user_dir:
            return []

        data_paths = []
        if dot_cursor.exists():
            data_paths.append(str(dot_cursor))
        if user_dir:
            data_paths.append(str(user_dir))

        return [
            AgentInstallation(
                id="cursor:local",
                agentId=self.id,
                name=self.name,
                rootPath=str(dot_cursor if dot_cursor.exists() else user_dir),
                dataPaths=data_paths,
                platform=ctx.os_name,
                enabled=True,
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
            modelIdentification="supported",
            projectIdentification="unavailable",
            actualCost="unavailable",
            quotaInformation="unavailable",
            liveMonitoring="partial",
            historicalImport="partial",
            notes=[
                "Cursor local SQLite stores session timestamps and model identifiers without exact token totals; token fields remain null."
            ],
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
            ai_db = base / "ai-tracking" / "ai-code-tracking.db"
            if ai_db.exists():
                files_examined += 1
                st = ai_db.stat()
                prev = new_files_cp.get(str(ai_db))
                if not prev or prev.mtime_ns != st.st_mtime_ns or prev.size != st.st_size:
                    con = open_sqlite_readonly(ai_db)
                    if con:
                        try:
                            cur = con.cursor()
                            tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                            if "conversation_summaries" in tables:
                                for idx, row in enumerate(cur.execute("SELECT updatedAt, model FROM conversation_summaries")):
                                    ts = parse_timestamp_iso(row[0])
                                    if not ts:
                                        continue
                                    model = sanitize_model_label(str(row[1] or ""))
                                    src_id = f"cs:{idx}:{row[0]}"
                                    events.append(
                                        UsageEvent(
                                            id=_stable_id(self.id, src_id),
                                            agentId=self.id,
                                            provider=self.pricing.classify_provider(model) if model else None,
                                            model=model,
                                            sessionId=f"cursor_cs_{idx}",
                                            timestamp=ts,
                                            eventType="session_start",
                                            status="metadata_only",
                                            sourceRecordId=src_id,
                                            sourceSchemaVersion="cursor-tracking-db-v1",
                                            measurement="observed",
                                            metadata={"provenance": "cursor.conversation_summaries"},
                                        )
                                    )
                            if "ai_code_hashes" in tables:
                                for idx, row in enumerate(cur.execute("SELECT timestamp, model FROM ai_code_hashes")):
                                    ts = parse_timestamp_iso(row[0])
                                    if not ts:
                                        continue
                                    model = sanitize_model_label(str(row[1] or ""))
                                    src_id = f"ach:{idx}:{row[0]}"
                                    events.append(
                                        UsageEvent(
                                            id=_stable_id(self.id, src_id),
                                            agentId=self.id,
                                            provider=self.pricing.classify_provider(model) if model else None,
                                            model=model,
                                            sessionId=f"cursor_ach_{ts[:10]}",
                                            timestamp=ts,
                                            eventType="model_request",
                                            status="metadata_only",
                                            sourceRecordId=src_id,
                                            sourceSchemaVersion="cursor-tracking-db-v1",
                                            measurement="observed",
                                            metadata={"provenance": "cursor.ai_code_hashes"},
                                        )
                                    )
                        finally:
                            con.close()
                    new_files_cp[str(ai_db)] = FileCheckpoint(
                        path=str(ai_db), inode=st.st_ino, size=st.st_size, mtime_ns=st.st_mtime_ns, byte_offset=st.st_size
                    )

            vscdb = base / "globalStorage" / "state.vscdb"
            if vscdb.exists():
                files_examined += 1
                st = vscdb.stat()
                prev = new_files_cp.get(str(vscdb))
                if not prev or prev.mtime_ns != st.st_mtime_ns or prev.size != st.st_size:
                    con = open_sqlite_readonly(vscdb)
                    if con:
                        try:
                            cur = con.cursor()
                            for key, val in cur.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'"):
                                try:
                                    obj = json.loads(val) if isinstance(val, str) else {}
                                except Exception:
                                    continue
                                ts = parse_timestamp_iso(obj.get("lastUpdatedAt") or obj.get("createdAt"))
                                if not ts:
                                    continue
                                cid = str(key).split(":", 1)[-1]
                                src_id = f"composer:{cid}"
                                events.append(
                                    UsageEvent(
                                        id=_stable_id(self.id, src_id),
                                        agentId=self.id,
                                        provider=None,
                                        model=None,
                                        sessionId=f"cursor_{cid}",
                                        timestamp=ts,
                                        eventType="session_start",
                                        status="metadata_only",
                                        sourceRecordId=src_id,
                                        sourceSchemaVersion="cursor-vscdb-v1",
                                        measurement="observed",
                                        metadata={"provenance": "cursor.composerData"},
                                    )
                                )
                        except Exception:
                            pass
                        finally:
                            con.close()
                    new_files_cp[str(vscdb)] = FileCheckpoint(
                        path=str(vscdb), inode=st.st_ino, size=st.st_size, mtime_ns=st.st_mtime_ns, byte_offset=st.st_size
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
            message=f"Found {len(found)} Cursor installation(s)" if found else "No Cursor data directory detected",
            checkedAt=now_utc_iso(),
        )

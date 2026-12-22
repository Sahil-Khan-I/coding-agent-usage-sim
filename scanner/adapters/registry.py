"""Adapter registry, compatibility matrix builder, and discovery/scan orchestrator."""

from __future__ import annotations

import time
import uuid
from typing import Callable, Optional

from scanner.adapters.base import AgentAdapter, DiscoveryContext, ScanOptions
from scanner.adapters.claude_code import ClaudeCodeAdapter
from scanner.adapters.codex import CodexAdapter
from scanner.adapters.cursor import CursorAdapter
from scanner.adapters.gemini_cli import GeminiCliAdapter
from scanner.adapters.ide_and_cli import (
    AntigravityAdapter,
    ClineAdapter,
    ContinueAdapter,
    HermesAdapter,
    KiloCodeAdapter,
    PiAdapter,
    RooCodeAdapter,
    SimpleMetadataAdapter,
)
from scanner.adapters.local_gateways import GatewayJsonlAdapter, LMStudioAdapter, OllamaAdapter
from scanner.adapters.opencode import OpenCodeAdapter
from scanner.pricing import PricingRegistry
from scanner.schemas import AgentCapabilities, AgentInstallation, ScanProgress
from scanner.storage.sqlite_store import SQLiteStore


def build_adapters(pricing: Optional[PricingRegistry] = None) -> list[AgentAdapter]:
    p = pricing or PricingRegistry.load()
    return [
        ClaudeCodeAdapter(p),
        CodexAdapter(p),
        GeminiCliAdapter(p),
        HermesAdapter(p),
        PiAdapter(p),
        CursorAdapter(p),
        OpenCodeAdapter(p),
        AntigravityAdapter(),
        ClineAdapter(p),
        RooCodeAdapter(p),
        KiloCodeAdapter(p),
        ContinueAdapter(),
        SimpleMetadataAdapter(
            "copilot",
            "GitHub Copilot",
            [".config/github-copilot", "Library/Application Support/Code/User/globalStorage/github.copilot-chat"],
            ["**/*.json"],
            has_sessions=False,
            note="Detects GitHub Copilot local config/extension presence; cloud usage metrics are not stored locally.",
        ),
        SimpleMetadataAdapter(
            "windsurf",
            "Windsurf",
            [".codeium/windsurf", ".windsurf"],
            ["**/*.json"],
            has_sessions=False,
            note="Detects Windsurf local configuration and MCP setup without token telemetry.",
        ),
        SimpleMetadataAdapter(
            "aider",
            "Aider",
            [".aider"],
            ["*.json", "*.jsonl"],
            has_sessions=True,
            note="Detects ~/.aider logs when present.",
        ),
        SimpleMetadataAdapter(
            "amazon_q",
            "Amazon Q Developer",
            [".aws/amazonq"],
            ["**/*.json"],
            has_sessions=False,
            note="Detects Amazon Q Developer local directory without token telemetry.",
        ),
        SimpleMetadataAdapter(
            "openclaw",
            "OpenClaw",
            [".openclaw", ".clawdbot", ".moltbot"],
            ["**/*.jsonl"],
            has_sessions=True,
            note="Counts session JSONL files without token telemetry.",
        ),
        SimpleMetadataAdapter(
            "amp",
            "Amp",
            [".local/share/amp", ".amp"],
            ["threads/*"],
            has_sessions=True,
            note="Counts Amp thread metadata files without token telemetry.",
        ),
        SimpleMetadataAdapter(
            "kimi_code",
            "Kimi CLI / Code",
            [".kimi", ".kimi-code"],
            ["sessions/**/*.jsonl", "sessions/**/*.json"],
            has_sessions=True,
            note="Counts Kimi CLI session files without token telemetry.",
        ),
        OllamaAdapter(),
        LMStudioAdapter(),
        GatewayJsonlAdapter("llamacpp", "llama.cpp", [".llama.cpp", ".config/llama.cpp"], p),
        GatewayJsonlAdapter("vllm", "vLLM", [".vllm", ".config/vllm"], p),
        GatewayJsonlAdapter("openrouter", "OpenRouter Logs", [".openrouter"], p),
        GatewayJsonlAdapter("litellm", "LiteLLM", [".litellm", ".config/litellm"], p),
        GatewayJsonlAdapter("openai_compat", "OpenAI-Compatible Endpoint", [".agentscope/custom-logs"], p),
    ]


def build_compatibility_matrix(pricing: Optional[PricingRegistry] = None) -> list[dict]:
    dummy_ctx = DiscoveryContext()
    rows = []
    for adapter in build_adapters(pricing):
        dummy_inst = AgentInstallation(
            id=f"{adapter.id}:matrix",
            agentId=adapter.id,
            name=adapter.name,
            rootPath="",
            platform=dummy_ctx.os_name,
        )
        caps: AgentCapabilities = adapter.capabilities(dummy_inst)
        rows.append({
            "agentId": adapter.id,
            "name": adapter.name,
            "version": adapter.version,
            "capabilities": caps.model_dump(by_alias=True),
        })
    return rows


def discover_all(
    store: Optional[SQLiteStore] = None,
    ctx: Optional[DiscoveryContext] = None,
    pricing: Optional[PricingRegistry] = None,
) -> list[dict]:
    c = ctx or DiscoveryContext()
    adapters = build_adapters(pricing)
    found_rows: list[dict] = []
    for adapter in adapters:
        installations = adapter.discover(c)
        for inst in installations:
            caps = adapter.capabilities(inst).model_dump(by_alias=True)
            if store is not None:
                store.upsert_installation(inst, caps)
            row = inst.model_dump(by_alias=True)
            row["capabilities"] = caps
            found_rows.append(row)
    return found_rows


def scan_all(
    store: SQLiteStore,
    ctx: Optional[DiscoveryContext] = None,
    options: Optional[ScanOptions] = None,
    agent_ids: Optional[set[str]] = None,
    on_progress: Optional[Callable[[ScanProgress], None]] = None,
    pricing: Optional[PricingRegistry] = None,
    mode: str = "incremental",
) -> ScanProgress:
    t0 = time.monotonic()
    run_id = f"scan_{uuid.uuid4().hex[:10]}"
    started_at = _now_iso()
    c = ctx or DiscoveryContext()
    opts = options or ScanOptions()

    # Load excluded projects and enabled flags from DB
    with store.connect() as con:
        excluded_rows = con.execute("SELECT project_id FROM projects WHERE excluded = 1").fetchall()
        opts.excluded_project_ids |= {r["project_id"] for r in excluded_rows}
        disabled_rows = con.execute("SELECT agent_id FROM installations WHERE enabled = 0").fetchall()
        disabled_agents = {r["agent_id"] for r in disabled_rows}

    adapters = build_adapters(pricing)
    progress = ScanProgress(
        runId=run_id,
        status="running",
        mode="full" if mode == "full" else "incremental",
    )
    store.record_scan_run(progress, started_at)

    discovered_count = 0
    touched_sessions = 0
    diagnostics: list[str] = []

    try:
        for adapter in adapters:
            if agent_ids and adapter.id not in agent_ids:
                continue
            if adapter.id in disabled_agents:
                diagnostics.append(f"Skipped disabled adapter: {adapter.id}")
                continue
            installations = adapter.discover(c)
            if not installations:
                continue
            discovered_count += len(installations)
            progress.agents_discovered = discovered_count
            progress.current_agent = adapter.name
            if on_progress:
                progress.elapsed_ms = int((time.monotonic() - t0) * 1000)
                on_progress(progress)

            for inst in installations:
                caps = adapter.capabilities(inst).model_dump(by_alias=True)
                store.upsert_installation(inst, caps)
                cp = None if mode == "full" else store.get_checkpoint(adapter.id)
                result = adapter.scan(inst, checkpoint=cp, options=opts)
                if hasattr(result, "events"):
                    ev_list = result.events
                    progress.files_examined += result.files_examined
                    progress.files_discovered += result.files_examined
                    progress.files_read += result.files_examined
                    progress.unsupported_records += result.unsupported_records
                    if result.checkpoint is not None:
                        store.save_checkpoint(result.checkpoint)
                else:
                    ev_list = list(result)

                ingest_stats = store.ingest_events(ev_list)
                progress.events_processed += len(ev_list)
                progress.events_inserted += int(ingest_stats.get("inserted", 0))
                progress.duplicates_skipped += int(ingest_stats.get("skipped", 0))
                touched_sessions += int(ingest_stats.get("sessions_touched", 0))
                progress.sessions_imported = touched_sessions
                if ev_list or result.unsupported_records if hasattr(result, "unsupported_records") else False:
                    diagnostics.append(
                        f"{adapter.id}: parsed={len(ev_list)}, inserted={ingest_stats.get('inserted', 0)}, "
                        f"skipped_dup={ingest_stats.get('skipped', 0)}, sessions_touched={ingest_stats.get('sessions_touched', 0)}"
                    )
                progress.diagnostics = diagnostics[-30:]
                progress.elapsed_ms = int((time.monotonic() - t0) * 1000)
                if on_progress:
                    on_progress(progress)

        progress.status = "completed"
        progress.current_agent = None
        progress.diagnostics = diagnostics[-30:]
        progress.elapsed_ms = int((time.monotonic() - t0) * 1000)
        store.record_scan_run(progress, started_at, _now_iso())
        return progress
    except Exception as exc:
        progress.status = "failed"
        progress.error = str(exc)
        progress.elapsed_ms = int((time.monotonic() - t0) * 1000)
        store.record_scan_run(progress, started_at, _now_iso())
        raise


def _now_iso() -> str:
    import datetime as dt
    return dt.datetime.now(dt.timezone.utc).isoformat()

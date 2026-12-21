"""Explicitly tagged interactive demo seeder (measurement='simulated')."""

from __future__ import annotations

import datetime as dt
import hashlib

from scanner.pricing import PricingRegistry
from scanner.schemas import CostBreakdown, TokenBreakdown, UsageEvent
from scanner.storage.sqlite_store import SQLiteStore


def seed_interactive_demo(store: SQLiteStore) -> dict[str, int]:
    """Seed realistic multi-agent simulated sessions tagged measurement='simulated'."""
    store.delete_simulated_data()
    reg = PricingRegistry.load()
    now = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    events: list[UsageEvent] = []

    configs = [
        ("claude_code", "anthropic", "claude-sonnet-4-6", "proj_demo_web", "acme-web-app", 14),
        ("codex", "openai", "gpt-5.4", "proj_demo_api", "core-api-service", 10),
        ("gemini_cli", "google", "gemini-2.5-pro", "proj_demo_ml", "eval-pipeline", 6),
    ]

    for agent_id, provider, model, proj_id, proj_label, sess_count in configs:
        for s_idx in range(sess_count):
            day_offset = (s_idx * 2) % 28
            base_ts = now - dt.timedelta(days=day_offset, hours=(s_idx % 8) + 1)
            sid = f"demo_{agent_id}_{s_idx}"
            # Session start
            events.append(
                UsageEvent(
                    id=f"sim_{hashlib.sha256(f'{sid}:start'.encode()).hexdigest()[:20]}",
                    agentId=agent_id,
                    provider=provider,
                    model=model,
                    sessionId=sid,
                    projectId=proj_id,
                    timestamp=base_ts.isoformat(),
                    eventType="session_start",
                    status="ok",
                    sourceRecordId=f"sim:{sid}:0",
                    sourceSchemaVersion="agentscope-demo-v1",
                    measurement="simulated",
                    metadata={"projectLabel": proj_label, "mode": "interactive"},
                )
            )
            turns = 4 + (s_idx % 5)
            for t in range(turns):
                t_ts = base_ts + dt.timedelta(seconds=35 * (t + 1))
                inp = 3200 + t * 1900 + s_idx * 400
                cr = 9500 + t * 6500 if t > 0 else 0
                out = 680 + (t % 3) * 420
                rs = 320 if provider in ("openai", "google") else None
                est, p_ver, _ = reg.estimate_usd(
                    model,
                    input_tokens=inp,
                    output_tokens=out,
                    cache_read_tokens=cr,
                    reasoning_tokens=rs or 0,
                )
                events.append(
                    UsageEvent(
                        id=f"sim_{hashlib.sha256(f'{sid}:req:{t}'.encode()).hexdigest()[:20]}",
                        agentId=agent_id,
                        provider=provider,
                        model=model,
                        sessionId=sid,
                        projectId=proj_id,
                        timestamp=t_ts.isoformat(),
                        durationMs=1800 + t * 350,
                        eventType="model_request",
                        tokens=TokenBreakdown(input=inp, output=out, cacheRead=cr, cacheWrite=0, reasoning=rs),
                        cost=CostBreakdown(actualUsd=None, estimatedUsd=est, pricingVersion=p_ver),
                        status="ok",
                        sourceRecordId=f"sim:{sid}:req:{t}",
                        sourceSchemaVersion="agentscope-demo-v1",
                        measurement="simulated",
                        metadata={
                            "projectLabel": proj_label,
                            "contextSizeTokens": inp + cr,
                            "provenance": "agentscope.simulated_demo",
                        },
                    )
                )
                # Tool events
                tool_ts = t_ts + dt.timedelta(seconds=8)
                ev_type = "file_read" if t % 3 == 0 else ("file_write" if t % 3 == 1 else "command")
                tool_name = "read_file" if ev_type == "file_read" else ("edit_file" if ev_type == "file_write" else "bash")
                events.append(
                    UsageEvent(
                        id=f"sim_{hashlib.sha256(f'{sid}:tool:{t}'.encode()).hexdigest()[:20]}",
                        agentId=agent_id,
                        provider=provider,
                        model=model,
                        sessionId=sid,
                        projectId=proj_id,
                        timestamp=tool_ts.isoformat(),
                        durationMs=240 + t * 90,
                        eventType=ev_type,  # type: ignore[arg-type]
                        status="ok",
                        sourceRecordId=f"sim:{sid}:tool:{t}",
                        sourceSchemaVersion="agentscope-demo-v1",
                        measurement="simulated",
                        metadata={
                            "projectLabel": proj_label,
                            "toolName": tool_name,
                            "toolCategory": "file_read" if ev_type == "file_read" else ("file_edit" if ev_type == "file_write" else "shell"),
                            "fileName": "router.ts" if t % 2 == 0 else "schema.py",
                        },
                    )
                )

    return store.ingest_events(events)

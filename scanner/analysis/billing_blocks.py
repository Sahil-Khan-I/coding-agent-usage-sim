"""Rolling 5-hour billing/quota block analysis (adapted from ccusage's MIT session-blocks algorithm)."""

from __future__ import annotations

import datetime as dt
from typing import Any, Optional

from scanner.storage.sqlite_store import SQLiteStore


def _parse_utc(ts: str) -> dt.datetime:
    s = ts.replace("Z", "+00:00")
    d = dt.datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc)


def _floor_hour_utc(d: dt.datetime) -> dt.datetime:
    return d.replace(minute=0, second=0, microsecond=0)


def compute_billing_blocks(
    store: SQLiteStore,
    *,
    block_hours: int = 5,
    agent_id: Optional[str] = None,
    include_simulated: bool = False,
    limit: int = 30,
) -> dict[str, Any]:
    """
    Group observed model_request events into rolling N-hour billing blocks.
    Returns active block burn rate, projected spend, time until reset, and recent blocks.
    """
    duration = dt.timedelta(hours=max(1, int(block_hours)))
    clauses = [
        "event_type = 'model_request'",
        "(input_tokens IS NOT NULL OR output_tokens IS NOT NULL)",
    ]
    params: list[Any] = []
    if not include_simulated:
        clauses.append("measurement != 'simulated'")
    if agent_id:
        clauses.append("agent_id = ?")
        params.append(agent_id)

    with store.connect() as con:
        rows = con.execute(
            f"""
            SELECT timestamp, agent_id, model, input_tokens, output_tokens,
                   cache_read_tokens, cache_write_tokens, estimated_usd
            FROM events
            WHERE {' AND '.join(clauses)}
            ORDER BY timestamp ASC
            """,
            params,
        ).fetchall()

    now = dt.datetime.now(tz=dt.timezone.utc)
    blocks: list[dict[str, Any]] = []
    cur: Optional[dict[str, Any]] = None

    for r in rows:
        ts = _parse_utc(r["timestamp"])
        if cur is None or ts >= cur["_end"] or (ts - cur["_last"]) >= duration:
            if cur is not None:
                blocks.append(cur)
            start = _floor_hour_utc(ts)
            cur = {
                "_start": start,
                "_end": start + duration,
                "_last": ts,
                "requests": 0,
                "inputTokens": 0,
                "outputTokens": 0,
                "cacheReadTokens": 0,
                "cacheWriteTokens": 0,
                "estimatedUsd": 0.0,
                "models": set(),
                "agents": set(),
            }
        cur["_last"] = ts
        cur["requests"] += 1
        cur["inputTokens"] += int(r["input_tokens"] or 0)
        cur["outputTokens"] += int(r["output_tokens"] or 0)
        cur["cacheReadTokens"] += int(r["cache_read_tokens"] or 0)
        cur["cacheWriteTokens"] += int(r["cache_write_tokens"] or 0)
        cur["estimatedUsd"] += float(r["estimated_usd"] or 0.0)
        if r["model"]:
            cur["models"].add(str(r["model"]))
        if r["agent_id"]:
            cur["agents"].add(str(r["agent_id"]))

    if cur is not None:
        blocks.append(cur)

    formatted: list[dict[str, Any]] = []
    active_block: Optional[dict[str, Any]] = None
    for b in reversed(blocks):
        start_dt: dt.datetime = b["_start"]
        end_dt: dt.datetime = b["_end"]
        last_dt: dt.datetime = b["_last"]
        is_active = end_dt > now and (now - last_dt) < duration
        elapsed_min = max(1.0, (min(now, last_dt) - start_dt).total_seconds() / 60.0)
        tot_tok = b["inputTokens"] + b["outputTokens"] + b["cacheReadTokens"] + b["cacheWriteTokens"]
        burn_tok_min = tot_tok / elapsed_min
        burn_usd_hr = b["estimatedUsd"] / (elapsed_min / 60.0)
        rem_min = max(0, int((end_dt - now).total_seconds() / 60.0)) if is_active else 0
        proj_usd = b["estimatedUsd"] + (burn_usd_hr * (rem_min / 60.0)) if is_active else b["estimatedUsd"]
        item = {
            "id": start_dt.isoformat(),
            "startTime": start_dt.isoformat(),
            "endTime": end_dt.isoformat(),
            "lastEventTime": last_dt.isoformat(),
            "isActive": is_active,
            "remainingMinutes": rem_min,
            "requests": b["requests"],
            "inputTokens": b["inputTokens"],
            "outputTokens": b["outputTokens"],
            "cacheReadTokens": b["cacheReadTokens"],
            "cacheWriteTokens": b["cacheWriteTokens"],
            "totalTokens": tot_tok,
            "estimatedUsd": round(b["estimatedUsd"], 4),
            "burnRateTokensPerMin": round(burn_tok_min, 1),
            "burnRateUsdPerHr": round(burn_usd_hr, 4),
            "projectedUsd": round(proj_usd, 4),
            "models": sorted(b["models"]),
            "agents": sorted(b["agents"]),
        }
        if is_active and active_block is None:
            active_block = item
        formatted.append(item)

    return {
        "blockHours": int(block_hours),
        "totalBlocks": len(formatted),
        "activeBlock": active_block,
        "blocks": formatted[:limit],
    }

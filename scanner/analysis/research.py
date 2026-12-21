"""Research workspace distributions, correlation, clustering, and anonymized exports (CSV/JSON/Parquet)."""

from __future__ import annotations

import csv
import io
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from scanner.storage.sqlite_store import SQLiteStore


def _pearson(xs: list[float], ys: list[float]) -> Optional[float]:
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    denx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    deny = math.sqrt(sum((y - my) ** 2 for y in ys))
    if denx == 0 or deny == 0:
        return None
    return round(num / (denx * deny), 4)


def get_research_summary(store: SQLiteStore, include_simulated: bool = False) -> dict[str, Any]:
    sim_filter = "" if include_simulated else "AND measurement != 'simulated'"
    with store.connect() as con:
        sess_rows = con.execute(
            f"""
            SELECT session_id, agent_id, duration_ms, event_count, model_requests, tool_calls,
                   errors, retries, input_tokens, output_tokens, cache_read_tokens, estimated_usd,
                   started_at
            FROM sessions
            WHERE 1=1 {sim_filter}
            ORDER BY started_at ASC
            """
        ).fetchall()

        missing_row = con.execute(
            f"""
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN input_tokens IS NULL THEN 1 ELSE 0 END) AS missing_input,
                SUM(CASE WHEN duration_ms IS NULL THEN 1 ELSE 0 END) AS missing_duration,
                SUM(CASE WHEN actual_usd IS NULL THEN 1 ELSE 0 END) AS missing_actual_cost,
                MIN(timestamp) AS min_ts,
                MAX(timestamp) AS max_ts
            FROM events
            WHERE 1=1 {sim_filter}
            """
        ).fetchone()

    durations_sec: list[float] = []
    tokens_per_sess: list[float] = []
    scatter: list[dict[str, Any]] = []
    clusters: Counter[str] = Counter()

    for r in sess_rows:
        tok = (r["input_tokens"] or 0) + (r["output_tokens"] or 0) + (r["cache_read_tokens"] or 0)
        dur = (r["duration_ms"] or 0) / 1000.0 if r["duration_ms"] is not None else None
        if dur is not None and tok > 0:
            durations_sec.append(dur)
            tokens_per_sess.append(float(tok))
            if len(scatter) < 300:
                scatter.append({
                    "sessionId": r["session_id"],
                    "agentId": r["agent_id"],
                    "durationSec": round(dur, 1),
                    "tokens": tok,
                    "toolCalls": int(r["tool_calls"]),
                    "estimatedUsd": round(float(r["estimated_usd"] or 0.0), 4),
                })

        tc = int(r["tool_calls"])
        reqs = int(r["model_requests"])
        if tc >= 25 or tok >= 500_000:
            clusters["Deep multi-step / high-context"] += 1
        elif tc >= 5 or reqs >= 5:
            clusters["Iterative coding"] += 1
        else:
            clusters["Short / metadata-only"] += 1

    # Histogram buckets for session token distribution
    buckets = [
        ("0-10K", 0, 10_000),
        ("10K-100K", 10_000, 100_000),
        ("100K-500K", 100_000, 500_000),
        ("500K-2M", 500_000, 2_000_000),
        ("2M+", 2_000_000, 10**12),
    ]
    token_dist = []
    for label, lo, hi in buckets:
        cnt = sum(
            1
            for r in sess_rows
            if lo <= ((r["input_tokens"] or 0) + (r["output_tokens"] or 0) + (r["cache_read_tokens"] or 0)) < hi
        )
        token_dist.append({"bucket": label, "sessions": cnt})

    total_ev = int(missing_row["total"] or 0)
    return {
        "schemaVersion": "agentscope-research-v1",
        "methodology": "Descriptive observational distributions over deduplicated local events; correlation does not establish causation.",
        "collectionPeriod": {
            "start": missing_row["min_ts"],
            "end": missing_row["max_ts"],
        },
        "missingDataSummary": {
            "totalEvents": total_ev,
            "missingInputTokens": int(missing_row["missing_input"] or 0),
            "missingMeasuredDuration": int(missing_row["missing_duration"] or 0),
            "missingActualCost": int(missing_row["missing_actual_cost"] or 0),
        },
        "durationTokenCorrelationR": _pearson(durations_sec, tokens_per_sess),
        "tokenDistribution": token_dist,
        "workloadClusters": [{"cluster": k, "sessions": v} for k, v in clusters.items()],
        "scatter": scatter,
    }


def export_dataset(
    store: SQLiteStore,
    fmt: str,
    out_path: Optional[Path] = None,
    include_simulated: bool = False,
) -> tuple[bytes, str]:
    """Export anonymized events (no raw paths/prompts/usernames) in JSON, CSV, or Parquet."""
    sim_filter = "" if include_simulated else "AND measurement != 'simulated'"
    with store.connect() as con:
        rows = con.execute(
            f"""
            SELECT id, agent_id, provider, model, session_id, parent_session_id, project_id,
                   timestamp, day_local, duration_ms, event_type,
                   input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, reasoning_tokens,
                   actual_usd, estimated_usd, pricing_version, status, measurement
            FROM events
            WHERE 1=1 {sim_filter}
            ORDER BY timestamp ASC
            """
        ).fetchall()

    records = [dict(r) for r in rows]
    fmt_low = fmt.lower()

    if fmt_low == "json":
        payload = {
            "schemaVersion": "agentscope-research-v1",
            "anonymized": True,
            "recordCount": len(records),
            "events": records,
        }
        data = json.dumps(payload, indent=2).encode("utf-8")
        if out_path:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)
        return data, "application/json"

    if fmt_low == "csv":
        buf = io.StringIO()
        fieldnames = [
            "id", "agent_id", "provider", "model", "session_id", "parent_session_id", "project_id",
            "timestamp", "day_local", "duration_ms", "event_type",
            "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens",
            "actual_usd", "estimated_usd", "pricing_version", "status", "measurement",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        for r in records:
            writer.writerow(r)
        data = buf.getvalue().encode("utf-8")
        if out_path:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(data)
        return data, "text/csv"

    if fmt_low == "parquet":
        import tempfile
        target = out_path or Path(tempfile.mkstemp(suffix=".parquet")[1])
        ok = store.export_parquet_with_duckdb(target)
        if not ok:
            raise RuntimeError("DuckDB is required for Parquet export; install with `pip install duckdb`.")
        data = target.read_bytes()
        if out_path is None:
            target.unlink(missing_ok=True)
        return data, "application/vnd.apache.parquet"

    raise ValueError(f"Unsupported export format: {fmt}")

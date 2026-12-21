"""Reproducible ingestion and query benchmarks for AgentScope."""

from __future__ import annotations

import argparse
import datetime as dt
import platform
import tempfile
import time
from pathlib import Path

from scanner.analysis.queries import get_overview, list_sessions
from scanner.schemas import CostBreakdown, TokenBreakdown, UsageEvent
from scanner.storage.sqlite_store import SQLiteStore


def generate_synthetic_events(n: int) -> list[UsageEvent]:
    base = dt.datetime(2026, 12, 1, 9, 0, tzinfo=dt.timezone.utc)
    events: list[UsageEvent] = []
    for i in range(n):
        sess = f"bench_sess_{i // 20}"
        ts = (base + dt.timedelta(seconds=i * 15)).isoformat()
        events.append(
            UsageEvent(
                id=f"bench_{i}",
                agentId="claude_code" if i % 2 == 0 else "codex",
                provider="anthropic" if i % 2 == 0 else "openai",
                model="claude-sonnet-4-6" if i % 2 == 0 else "gpt-5.4",
                sessionId=sess,
                projectId=f"proj_{i % 10}",
                timestamp=ts,
                durationMs=1200,
                eventType="model_request" if i % 3 != 0 else "file_read",
                tokens=TokenBreakdown(input=2000, output=300, cacheRead=6000, cacheWrite=0, reasoning=50),
                cost=CostBreakdown(estimatedUsd=0.012, pricingVersion="2026.12.1"),
                status="ok",
                sourceRecordId=f"bench_src_{i}",
                measurement="simulated",
            )
        )
    return events


def run_benchmark(counts: list[int]) -> list[dict]:
    results = []
    for n in counts:
        events = generate_synthetic_events(n)
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "bench.db"
            store = SQLiteStore(db_path)

            t0 = time.perf_counter()
            store.ingest_events(events)
            ingest_s = time.perf_counter() - t0

            t1 = time.perf_counter()
            ov = get_overview(store, include_simulated=True)
            overview_ms = (time.perf_counter() - t1) * 1000.0

            t2 = time.perf_counter()
            sess = list_sessions(store, include_simulated=True, limit=50)
            sessions_ms = (time.perf_counter() - t2) * 1000.0

            results.append({
                "events": n,
                "sessions": ov["totals"]["sessions"],
                "ingestSec": round(ingest_s, 3),
                "eventsPerSec": round(n / max(0.001, ingest_s)),
                "overviewQueryMs": round(overview_ms, 2),
                "sessionsPageMs": round(sessions_ms, 2),
                "dbSizeMb": round(db_path.stat().st_size / (1024 * 1024), 2),
                "returnedPageItems": len(sess["items"]),
            })
    return results


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--counts", nargs="+", type=int, default=[10_000, 100_000])
    args = parser.parse_args()
    print(f"Hardware: {platform.system()} {platform.release()} ({platform.machine()}), Python {platform.python_version()}")
    for row in run_benchmark(args.counts):
        print(row)


if __name__ == "__main__":
    main()

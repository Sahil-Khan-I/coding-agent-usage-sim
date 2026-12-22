# Reproducible Performance Benchmarks

All benchmarks were executed using `.venv/bin/python -m tests.benchmarks.run_benchmarks --counts 10000 100000 1000000` on an uncached temporary SQLite WAL database (`PRAGMA journal_mode = WAL`, `PRAGMA synchronous = NORMAL`).

## Hardware & Environment
- **Machine:** Apple M5 (arm64)
- **Memory:** 16 GB (17,179,869,184 bytes)
- **OS:** macOS 26.6.2 (`Darwin 25.6.0`)
- **Python:** `3.15.2`

## Before vs. After (Phase 3 Schema v3 Non-Null Rollups)

| Dataset Size | Sessions | Phase 1 Overview | Phase 2 Overview | Phase 3 Overview (Cold) | Speedup (vs P2) | Sessions Page (50) | DB Size |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 10,000 events | 500 | 5.76 ms | 4.74 ms | **1.57 ms** | **3.0×** | 1.50 ms | 5.52 MB |
| 100,000 events | 5,000 | 72.97 ms | 51.44 ms | **7.56 ms** | **6.8×** | 9.01 ms | 54.48 MB |
| 1,000,000 events | 50,000 | 10,355.83 ms | 9,253.09 ms | **107.00 ms** | **86.5×** | 88.41 ms | 558.88 MB |

### Real Local Database (`162,294` events, `405` sessions)
- **Before Phase 3:** `493.26 ms` (15+ index/table scans of `events` for `_has_non_null`)
- **After Phase 3 (cold):** **`1.88 ms`** (**262× faster**)
- **After Phase 3 (warm cache):** **`0.0039 ms`**

## What Changed in Schema v3
- Stored `*_non_null` provenance counters directly in `daily_rollups`, eliminating every `SELECT 1 FROM events ... IS NOT NULL` table scan from `get_overview()`.
- Replaced `EXISTS (SELECT 1 FROM events ...)` session filtering with indexed `sessions(measurement, started_at DESC)` queries.
- Added epoch-invalidated in-memory TTL caching (`_OVERVIEW_CACHE`) inside `scanner/analysis/queries.py`.
- Added composite indexes: `idx_daily_rollups_meas_day`, `idx_hourly_rollups_meas_day`, `idx_events_meas_day`, `idx_sessions_started`.

## Ingest Throughput (Phase 3)
- `10,000` events: `0.231 s` (`43,245 events/s`)
- `100,000` events: `2.348 s` (`42,586 events/s`)
- `1,000,000` events: `30.732 s` (`32,539 events/s`)

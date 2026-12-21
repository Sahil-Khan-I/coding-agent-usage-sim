# Reproducible Performance Benchmarks

All benchmarks were executed using `python -m tests.benchmarks.run_benchmarks --counts 10000 100000 1000000` on an uncached temporary SQLite WAL database (`PRAGMA journal_mode = WAL`, `PRAGMA synchronous = NORMAL`).

## Hardware & Environment
- **Machine:** Apple M5 (arm64)
- **Memory:** 16 GB (17,179,869,184 bytes)
- **OS:** macOS (`Darwin 25.6.0`)
- **Python:** `3.15.2`

## Measured Results

| Dataset Size | Sessions | Ingest Time | Ingest Throughput | Overview Query | Sessions Page (50 rows) | DB Size |
|---:|---:|---:|---:|---:|---:|---:|
| 10,000 events | 500 | 0.202 s | 49,527 events/s | 4.74 ms | 1.52 ms | 5.14 MB |
| 100,000 events | 5,000 | 2.113 s | 47,320 events/s | 51.44 ms | 7.71 ms | 50.96 MB |
| 1,000,000 events | 50,000 | 30.491 s | 32,796 events/s | 9,253.09 ms | 219.21 ms | 523.39 MB |

## Observations & Bottlenecks
- **Pre-aggregated `daily_rollups`, `hourly_rollups`, `tool_category_rollups`, and `priced_requests` counters** keep 100k-event overview queries at `51.44 ms` and 1M-event paginated session browsing at `219.21 ms`.
- At `1,000,000` events, per-agent `_has_non_null` provenance checks and `COUNT(DISTINCT project_id)` across `events` dominate `get_overview` (`9.25 s`); caching per-agent nullability bitmasks in `daily_rollups` is the next optimization step for sub-second 1M-event overview queries.
- **Reproduce locally:**
  ```bash
  .venv/bin/python -m tests.benchmarks.run_benchmarks --counts 10000 100000 1000000
  ```

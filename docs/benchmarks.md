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
| 10,000 events | 500 | 0.195 s | 51,197 events/s | 5.76 ms | 1.47 ms | 4.68 MB |
| 100,000 events | 5,000 | 1.990 s | 50,245 events/s | 72.97 ms | 7.63 ms | 46.65 MB |
| 1,000,000 events | 50,000 | 28.513 s | 35,071 events/s | 10,355.83 ms | 150.41 ms | 478.02 MB |

## Observations & Bottlenecks
- **Pre-aggregated rollups & session indexes** keep paginated session browsing under `151 ms` and 100k-event overview queries at `73 ms`.
- At `1,000,000` events, `get_overview` still scans `events.metadata_json` via `json_extract` to compute tool category counts (`10.36 s`); adding a dedicated `tool_category_rollups` table is the primary optimization path for multi-million-event datasets.
- **Reproduce locally:**
  ```bash
  .venv/bin/python -m tests.benchmarks.run_benchmarks --counts 10000 100000 1000000
  ```

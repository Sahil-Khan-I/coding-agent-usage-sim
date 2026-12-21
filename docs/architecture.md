# AgentScope Architecture & Repository Audit

## 1. Audit of Existing Repository (`coding-agent-usage-sim`)

Before transforming this repository into **AgentScope**, every existing file (`scripts/scan_usage.py`, `scripts/simulate.py`, `tests/fixtures.py`, `tests/test_simulation.py`, `.github/workflows/tests.yml`, `README.md`, and `LICENSE`) was audited.

### Reusable Logic Preserved
- **Tool classification (`TOOL_CATEGORY_MAP`, `classify_tool`)**: Maps concrete tool names (`bash`, `exec_command`, `edit_file`, `read_file`, `grep`, `mcp__*`, `spawn_agent`, `websearch`, `todowrite`) into normalized categories (`shell`, `file_edit`, `file_read`, `search`, `subagent`, `mcp_tool`, `web`, `planning`, `other`).
- **Provider & model tier classification (`classify_provider`, `classify_model_tier`, `sanitize_model_label`)**: Normalizes raw model strings and strips custom organization prefixes/URLs.
- **Pricing & Decimal Cost Engine (`scanner/pricing.py`, `packages/pricing/models.json`)**: Versioned multi-provider pricing registry (`v2026.12.2`, 14+ providers + custom imports/overrides, historical effective-date lookup, long-context/batch/priority rates) paired with `decimal.Decimal` arithmetic that avoids premature request-level rounding, never double-counts inclusive cached/reasoning tokens, and leaves unknown models `null` (`Unavailable`) rather than silently inheriting fallback rates.
- **Usage & Cost Analytics (`scanner/analysis/`)**: Strict separation of five financial metrics (`Actual Billed`, `Estimated API-Equivalent`, `Subscriptions`, `Local Inference`, `Simulated`), request-level Cost Explorer provenance, hybrid workload routing simulator with task-evaluation $/success tracking, Local vs Cloud hardware economics, and local ReportLab PDF / GitHub Markdown / HTML / CSV / ZIP report generation.
- **Agent format heuristics**:
  - *Claude Code*: UUID deduplication across resumed/forked `.jsonl` transcripts, streaming message max-aggregation by `message.id`, `tool_use.id` deduplication, `cc_is_prompt()` filtering out meta/compact-summary/sidechain/tool-result wrappers, `cc_mode()` distinguishing interactive vs SDK/headless entrypoints.
  - *Codex CLI*: Cumulative `total_token_usage` monotonic delta tracking, subtracting `cached_input_tokens` from `input_tokens` so uncached input and cache reads are never double-counted, `turn_context` `cwd`/`model`/`effort` tracking, `archived_sessions` date metadata fallback.
  - *Gemini CLI*: `tokens.cached` subtraction from `tokens.input`, `tokens.thoughts` reasoning extraction, `toolCalls` extraction.
  - *Hermes, Pi, Cursor, Antigravity, OpenCode, Kimi, GLM/OpenClaude, Windsurf, Amp, Cline, Roo Code*: Verified storage paths, read-only SQLite URI access (`mode=ro`), and capability boundaries.
- **Deterministic metrics**: `compute_longest_streak`, `percentile`, `median`, `compute_task_complexity`, `compute_reference_tier`.

### Separation of Observed vs. Synthetic Usage
- `scripts/simulate.py` and `tests/test_simulation.py` are preserved and continue to work without external dependencies (`python3 -m unittest discover -v` and `python3 -m scripts.simulate`).
- In AgentScope's unified event model and SQLite store, every record carries an explicit `measurement` field: `"observed"`, `"estimated"`, or `"simulated"`.
- Observed local logs are never mixed with synthetic simulation fixtures. An interactive demo mode is explicitly tagged `measurement = "simulated"` and visually badged in the UI.

## 2. System Architecture

```
+-----------------------------------------------------------------------+
|  apps/web (Next.js App Router, strict TS, Tailwind + ECharts + Motion)|
|  Loopback client -> FastAPI Local Service (authenticated origin/token)|
+-----------------------------------+-----------------------------------+
                                    | HTTP/JSON + SSE (127.0.0.1:4318)
+-----------------------------------v-----------------------------------+
|  scanner/api (FastAPI) & scanner/cli (agentscope CLI)                 |
|  - Loopback bind, Origin/Host guard, read-only source access          |
+-----------------------------------+-----------------------------------+
                                    |
+-----------------------------------v-----------------------------------+
|  scanner/discovery -> adapters -> parsers -> normalization -> dedup   |
|  - Incremental file checkpoints (inode/size/mtime/byte-offset)        |
|  - Streaming JSONL, partial write & truncation recovery               |
+-----------------------------------+-----------------------------------+
                                    |
+-----------------------------------v-----------------------------------+
|  scanner/storage (SQLite WAL + migrations + pre-aggregated rollups)   |
|  + optional DuckDB analytical export/query layer                      |
+-----------------------------------------------------------------------+
```

### Tauri Desktop Readiness
- The Next.js frontend communicates exclusively with the local FastAPI engine over `http://127.0.0.1:<port>` using typed contracts shared in `packages/schemas`.
- All filesystem access, SQLite persistence, and Git read-only correlation live inside `scanner/`, making it straightforward to bundle `scanner` as a Tauri sidecar binary and serve `apps/web` statically inside a desktop WebView.

## 3. Data & Measurement Principles
1. **Null means unavailable**: Missing metrics (e.g., Cursor token counts, subscription quotas) remain `null` and render as `Unavailable` — never coerced to `0`.
2. **No double counting**: Cumulative counters (Codex `total_token_usage`), streamed message chunks (Claude Code `message.id`), forked sessions (`uuid`), and cache-inclusive `input_tokens` are normalized via deterministic rules with recorded provenance.
3. **Privacy-first by default**: Raw prompts, responses, and code snippets are never persisted by default; content inspection is an explicit local-only opt-in.
4. **MIT License preserved**: Root `LICENSE` remains `MIT License`.

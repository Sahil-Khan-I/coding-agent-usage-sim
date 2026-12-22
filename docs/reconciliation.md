# Token Accounting Reconciliation Report

Verified read-only against authorized local telemetry (`~/.agentscope/agentscope.db`, schema v3) and raw source JSONL logs without modifying any source files or persisting raw prompts.

## OpenAI Codex CLI (`~/.codex/sessions` + `~/.codex/archived_sessions`)

- **Files examined:** `11` JSONL files (`11` sessions containing `event_msg.token_count` cumulative records)
- **Method:** Last `info.total_token_usage` per session compared against SQLite `SUM(...)` of normalized per-request deltas (`event_type = 'model_request'`), subtracting `cached_input_tokens` from inclusive `input_tokens`.

| Metric | Raw Source Total | SQLite Normalized Total | Discrepancy |
|---|---:|---:|---:|
| Sessions | 11 | 11 | **0** |
| Model requests | — | 1,933 | — |
| Uncached input tokens | 3,949,661 | 3,949,661 | **0** |
| Cached input tokens | 325,902,583 | 325,902,583 | **0** |
| Output tokens | 625,226 | 625,226 | **0** |
| Reasoning tokens (subset of output) | 91,781 | 91,781 | **0** |

## Claude Code (`~/.claude`)

- **Discovery state:** Installed (`~/.claude` exists)
- **Project JSONL files:** `0` under `~/.claude/projects/`
- **Classification:** Detected with no usable session records (not counted as zero token consumption; unit-verified via sanitized fixture tests in `tests/unit/test_agentscope.py`).

## Cursor / OpenCode / Antigravity / Ollama

- **Cursor:** `158,406` metadata/activity events across `334` sessions; token counts remain `null` (`Unavailable`) because local storage does not expose exact provider token totals.
- **OpenCode:** `2` sessions discovered without token telemetry (`null`).
- **Antigravity:** `53` metadata records discovered without token telemetry (`null`).
- **Ollama:** `5` local inference records discovered (`$0.00` API fee, hardware/electricity modeled separately in `/local`).

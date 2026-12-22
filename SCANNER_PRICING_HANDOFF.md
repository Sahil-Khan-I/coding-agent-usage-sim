# AgentScope — Scanner & Pricing Reliability Overhaul Handoff

**Branch:** `feat/agentscope-platform`  
**Database Backup:** `~/.agentscope/agentscope.db.bak-pre-overhaul-20261222-121833`

---

## 1. Root Causes Identified (with Observed Evidence)

1. **Missing Codex Historical Sessions (44 of 56 missing):**
   - `~/.codex/state_5.sqlite` (`threads` table) contained **56 sessions** dating back to `2026-09-06`, while `~/.codex/sessions/**/*.jsonl` only held **8 rollout files** (Dec 17–22) and `agentscope.db` only had **12 sessions**. `CodexAdapter` ignored `archived_sessions/`, `CODEX_HOME`, and `state_5.sqlite`.
2. **0% Pricing Coverage on Codex Requests (`$0.0000` across 333M+ tokens):**
   - `packages/pricing/models.json` (`v2026.12.2`) lacked the 2026 models observed in local logs (`gpt-6.2-sol`, `gpt-5.6-sol`, `gpt-6.3-astra`, `gpt-6-luna`), causing 100% of Codex's 2,011 tokenized requests to have `estimated_usd = NULL`.
3. **GitHub Copilot Sessions Completely Missed (0 of 2 imported):**
   - `SimpleMetadataAdapter("copilot", ...)` did not scan `~/.copilot/session-state/*/events.jsonl` and had `has_sessions=False`, missing 2 sessions and 27 `session.usage_record` events with exact token breakdowns (`gpt-6-luna`).
4. **OpenCode Token & Model Telemetry Ignored:**
   - `OpenCodeAdapter` only queried `SELECT id, time_updated FROM session` and emitted `metadata_only` events with `model=None` and `0` tokens, ignoring `opencode.db`'s `message` table (which contains `modelID`, `providerID`, and `tokens`).
5. **Model Label Sanitization Stripped Tags (`:`):**
   - `sanitize_model_label()` in `scanner/security/guards.py` stripped `:`, turning `qwen2.5-coder:14b` into `qwen2.5-coder14b`.
6. **Global Filter Defaulted to `30d`:**
   - `apps/web/hooks/useGlobalFilters.ts` defaulted to `30d`, hiding older historical sessions on initial load.

---

## 2. Implemented Fixes

- **Codex Adapter (`scanner/adapters/codex.py`):** Added `CODEX_HOME` support, `archived_sessions/**/*.jsonl` scanning, read-only `state_5.sqlite` (`threads` + `thread_spawn_edges`) fallback for historical sessions whose rollout JSONL files were removed on disk (marked `status="summary_only"` without fabricating token splits), and cumulative counter delta safety.
- **Copilot Adapter (`scanner/adapters/copilot.py`):** Dedicated adapter parsing `~/.copilot/session-state/*/events.jsonl`, `session.usage_record` (including `copilotUsage.tokenDetails` uncached input vs cache_read/cache_write), `session.auto_mode_resolved`, and `tool.execution_complete`, deduplicated by `usageId`.
- **OpenCode Adapter (`scanner/adapters/opencode.py`):** Full `opencode.db` `session`, `message`, and `part` parsing with `modelID`, `providerID`, `tokens`, and local `$0.00` accounting for Ollama/local providers.
- **Claude Code & Guards (`scanner/adapters/claude_code.py`, `scanner/security/guards.py`):** Added `CLAUDE_CONFIG_DIR` support and preserved `:` in `sanitize_model_label()`.
- **Model Identity & Pricing (`scanner/model_identity.py`, `scanner/pricing.py`, `packages/pricing/models.json`):**
  - Updated pricing registry to `v2026.12.3` (30 models) with verified 2026 rates for `gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6.1-terra`, `gpt-6-luna`, `gpt-5.6-sol`, `grok-4.7`, `claude-opus-5.6`, `claude-sonnet-5.6`, `claude-haiku-5.5`.
  - Added auditable `model_overrides` and `pricing_snapshots` SQLite tables, preserving ambiguity (`default`, `auto`, `unknown`) without silent fallback substitution.
- **Historical Backfill, Repricing & Diagnostics (`scanner/adapters/registry.py`, `scanner/storage/sqlite_store.py`, `scanner/analysis/reconciliation.py`, `scanner/analysis/diagnostics.py`, `scanner/cli/main.py`):**
  - Added safe idempotent `backfill_history()`, `reprice_events()` with before/after snapshots, `reconcile_agents()`, `audit_pricing_coverage()`, and `run_integrity_audit()`.
  - Added CLI commands: `reconcile`, `models-audit`, `backfill`, `reprice`, `integrity`, `pricing-verify`.
- **API, Frontend & Reports (`scanner/api/server.py`, `scanner/analysis/reports.py`, `apps/web/app/data-quality/page.tsx`, `apps/web/app/agents/page.tsx`, `apps/web/hooks/useGlobalFilters.ts`):**
  - Added `/api/diagnostics/*`, `/api/backfill`, `/api/pricing/overrides`, `/api/pricing/reprice` cache invalidation, `All Time` (`all`) default filter, Coverage & Reconciliation UI with inline alias mapping & backfill/reprice triggers, and reconciliation tables in Markdown/PDF reports.

---

## 3. Mandatory Before-and-After Comparison (Real Local Database)

| Metric | Before Correction | After Correction | Difference | Remaining Limitations |
| --- | ---: | ---: | ---: | --- |
| Discovered agents | 7 | 7 | 0 | Claude Code has 0 local project transcripts on this machine |
| Agents with usable token/cost data | 1 (Codex) | 3 (Codex, Copilot, OpenCode) | +2 | Cursor, Antigravity, Ollama lack per-turn token counts locally |
| Discovered historical sessions (source) | 440 | 440 | 0 | — |
| Imported sessions (DB) | 407 | 453 | +46 | Cursor/Antigravity retain 13 older DB sessions from prior scans |
| Codex sessions imported | 12 | 56 | +44 | 48 older threads are summary-only (rollout JSONL removed by Codex) |
| Copilot sessions imported | 0 | 2 | +2 | VS Code Copilot Chat cloud-only history has no local token telemetry |
| Tokenized model requests | 2,011 | 2,052 | +41 | +27 Copilot + 14 OpenCode |
| Observed input tokens | 4,003,399 | 4,048,291 | +44,892 | — |
| Observed output tokens | 633,932 | 647,051 | +13,119 | — |
| Observed cache read tokens | 329,746,463 | 330,311,670 | +565,207 | — |
| Unpriced tokenized requests | 2,011 | 0 | -2,011 | 0 remaining |
| Request-level pricing coverage | 0.0% (0/2,011) | 100.0% (2,052/2,052) | +100.0% | — |
| Token-weighted I/O pricing coverage | 0.0% | 100.0% | +100.0% | — |
| Estimated API-equivalent expenditure | $0.0000 | $61.2309 | +$61.2309 | API-equivalent value only; not actual subscription billing |

---

## 4. Three-Way Reconciliation & Test Results

- **Database Integrity:** `Healthy: True | Sessions: 453 | Duplicates: 0 | Orphans: 0`
- **Three-Way Total Agreement:** `events=$61.2309`, `daily_rollups=$61.2309`, `sessions=$61.2309`, `Overview=$61.2309`, `Report=$61.2309` (0.0000 drift).
- **Python Test Suite (`.venv/bin/pytest -v`):** **16 passed, 15 subtests passed** in 4.22s.
- **TypeScript & Vitest (`tsc --noEmit` & `vitest run`):** **0 type errors, 3/3 Vitest tests passed**.

---

## 5. Working Diagnostic & Operational Commands

```bash
# Reconcile source sessions vs SQLite database
.venv/bin/agentscope reconcile
.venv/bin/agentscope reconcile --json

# Audit observed models against pricing registry
.venv/bin/agentscope models-audit

# Safe historical backfill (preserves existing data, idempotent) + reprice
.venv/bin/agentscope backfill
.venv/bin/agentscope backfill --agent codex --from 2026-09-01

# Reprice historical events and rebuild rollups
.venv/bin/agentscope reprice

# Full database integrity & drift audit
.venv/bin/agentscope integrity

# Start local API + dashboard
.venv/bin/agentscope serve --host 127.0.0.1 --port 4318
```

---

## 6. Git Commit Identifiers (`feat/agentscope-platform`)

- `2a3f2c9` — `fix(scanner): rebuild Codex, Copilot, OpenCode, and Claude Code historical discovery`
- `33d0414` — `feat(pricing): add model provenance, 2026 verified rates, backfill, reprice, and CLI diagnostics`
- `41c6ebf` — `feat(web,api): add reconciliation/backfill UI, All Time default, report coverage, and regression tests`

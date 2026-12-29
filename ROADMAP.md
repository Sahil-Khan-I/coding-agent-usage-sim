# Roadmap

## Community Edition (Open Source — MIT)
All single-developer functionality remains free, local-first, and independently usable:
- [x] Local read-only scanning across 26+ agent adapters (Codex, Claude Code, Copilot, Gemini CLI, OpenCode, Cursor, Antigravity, local gateways)
- [x] LiteLLM-synced pricing registry (`v2026.12.6`, 104 models) with strict provenance & decimal-safe arithmetic
- [x] Rolling 5-hour billing blocks (`ccusage`-style) & burn-rate forecasting
- [x] Historical reconciliation, backfill, repricing, and 3-way USD integrity audits
- [x] Consolidated 7-item Observatory UI, Session Profiler & Comparison, AI Wrapped PNG/SVG, and Reports Studio
- [x] One-command installer (`scripts/install.sh`), `agentscope launch`, and local macOS app bundle script
- [ ] Signed & notarized macOS desktop app + lightweight menu-bar companion (Tauri / Rust toolchain)
- [ ] Verified Windows & Linux desktop installers

## Future Commercial Extension Points (Planned — Not Yet Built)
Clean extension boundaries exist behind local-first storage without forcing accounts or cloud dependencies on individuals:
- Shared team workspaces & multi-device aggregation
- Centralized organization budgets & cost-center allocation
- Client profitability & GitHub PR cost attribution reports
- Optional end-to-end encrypted cloud sync

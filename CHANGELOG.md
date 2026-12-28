# Changelog

## v0.5.0 — 2026-12-29 (Pre-Launch Release)
- **Visual & UX Overhaul:** Graphite Lime dark theme set as primary alongside Ivory Sage light, Nord, and Dracula themes; custom `AgentScope` SVG brand mark; streamlined sidebar with collapsible Advanced group; enhanced `⌘K` Command Palette with theme switching and scan actions.
- **Session Profiler & Comparison:** Per-model attribution breakdown, model-switch timeline badges, largest-request quick jump, tool category counts, and side-by-side session comparison in `/sessions`.
- **Wrapped & Reports:** Added 1200×630 high-resolution PNG export, All-Time/Monthly/Annual periods, editable display name, and 4 card themes in `/wrapped`; updated Reports Studio to default to Lifetime and include Historical Reconciliation & Pricing Coverage tables.
- **Personal Budgets:** Added separate monthly API-equivalent and actual spend thresholds (`/api/settings/budgets`, Settings UI, Overview status pills) and previous-period delta comparisons on Overview.
- **Packaging, Installer & Launch Site:** Added `agentscope launch`, `agentscope --version`, `scripts/install.sh`, `scripts/build_macos_app.sh`, and standalone public landing page (`site/index.html`).

## v0.4.0 — 2026-12-22
- Rebuilt Codex (`state_5.sqlite` + `archived_sessions`), GitHub Copilot (`session.usage_record`), OpenCode (`opencode.db` `message` & `part`), and Claude Code discovery.
- Added model identity & provenance engine, verified 2026 pricing (`v2026.12.5`), auditable `model_overrides`, `backfill`, `reprice`, `reconcile`, `models-audit`, and `integrity` diagnostics.

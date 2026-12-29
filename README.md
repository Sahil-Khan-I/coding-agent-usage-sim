# AgentScope

**Your entire AI coding life, measured.**

**Live Site & Guide:** [https://agentscope.showstartup.workers.dev](https://agentscope.showstartup.workers.dev) *(free Cloudflare Workers domain — public showcase & docs; your actual coding logs always stay 100% local on `127.0.0.1`)*

AgentScope is a local-first activity monitor, token accountant, session profiler, and API-equivalent cost observatory for AI coding agents. All parsing, SQLite WAL storage, pricing calculations, and PDF/Markdown/PNG exports run 100% locally on `127.0.0.1` with zero telemetry or cloud uploads.

![AgentScope Observatory Overview](docs/screenshots/desktop-overview-dark.png)

---

## Quick Install & Launch (macOS & Linux)

Requires **Python 3.11+** (or 3.9+) and **Node.js 22+**.

```zsh
git clone https://github.com/Sahil-Khan-I/coding-agent-usage-sim.git agentscope
cd agentscope
bash scripts/install.sh
agentscope launch
```

Or run directly from the repo after bootstrapping (`bash scripts/bootstrap.sh`):
- `npm start` — Start the production FastAPI engine + Next.js observatory (`http://127.0.0.1:3000`).
- `npm run dev:open` — Start in development mode and open the browser automatically.

---

## Key Capabilities

- **Observatory Overview:** Track observed tokens, estimated API-equivalent value, active coding days, activity streaks, weekly day×hour heatmap, log-scaled activity calendar, period-over-period comparisons, and personal usage budgets.
- **Trustworthy Multi-Agent Capture:** Handles Codex `state_5.sqlite` + `archived_sessions`, Claude Code streaming deduplication (`message.id` / `uuid`), GitHub Copilot `session.usage_record` (`copilotUsage.tokenDetails`), OpenCode `opencode.db`, Gemini CLI, Cursor, Antigravity, and local gateways (Ollama, LM Studio, LiteLLM, vLLM).
- **Transparent Decimal Pricing Engine (`v2026.12.5`):** Never silently substitutes prices for unknown models, separates API-equivalent value from actual billing and subscriptions, and provides turn-level formula inspection in Cost Explorer.
- **Session Profiler & Comparison:** Inspect per-model breakdowns, model switches, tool categories, subagent lanes, and largest requests, or compare two sessions side by side.
- **AgentScope Wrapped & Reports Studio:** Export 1200×630 PNG/SVG recap cards and selectable-text PDF, Markdown, HTML, CSV, and ZIP bundles with project-name anonymization enabled by default.

<details>
<summary>More screenshots: Session Profiler, Data Quality & AI Wrapped</summary>

| Session Profiler | Coverage & Reconciliation | AI Wrapped |
| --- | --- | --- |
| ![Session Profiler](docs/screenshots/desktop-session-profiler.png) | ![Data Quality](docs/screenshots/desktop-data-quality.png) | ![AI Wrapped](docs/screenshots/desktop-wrapped.png) |

</details>

---

## Supported Integrations & Limitations

| Integration | Session History | Token Breakdown | Cost Estimation | Notes |
| --- | --- | --- | --- | --- |
| **OpenAI Codex CLI** | Full | Full (`sessions/`) / Summary (`state_5.sqlite`) | Official API rates | Older rotated rollouts preserve summary totals without inventing token splits |
| **Claude Code** | Full | Full (in/out/cache read/write) | Official API rates | Deduplicates streaming chunks & forked subagents |
| **GitHub Copilot** | Full | Full (`session.usage_record`) | Official API rates | Uses `copilotUsage.tokenDetails` for exact uncached vs cache splits |
| **Gemini CLI** | Full | Full (incl. thoughts & cache) | Official API rates | Separates cached tokens from input |
| **OpenCode** | Full | Full (`opencode.db` messages) | Local `$0.00` or API | Supports Ollama/local providers & cloud models |
| **Cursor / Antigravity** | Metadata | Unavailable locally | Unavailable | Local SQLite lacks token counts; shown honestly as `Unavailable` |
| **Ollama / LM Studio** | Local manifests / logs | Partial / Unavailable | `$0.00` local | Hardware ownership modeled in Local vs Cloud |

See [Compatibility Matrix](docs/compatibility-matrix.md) for all 26 adapters.

---

## Detailed Guide: How to Use AgentScope

### 1. First-Time Setup & Onboarding
1. Run `bash scripts/install.sh` once to create `.venv`, install Python & Node dependencies, build the Next.js production bundle, and link `agentscope` into `~/.local/bin/agentscope`.
2. Start AgentScope with `agentscope launch` (or `npm start` from the repo). The launcher starts the local FastAPI engine (`127.0.0.1:4318`) and built web observatory (`127.0.0.1:3000`, or the next free port such as `3100` if busy), verifies `/api/health`, opens your browser, and stops both processes cleanly on `Ctrl+C`.
3. Open **Onboarding** (`/onboarding`) to:
   - Click **Discover** to detect installed coding agents on your machine (`~/.codex`, `~/.claude`, `~/.copilot`, `~/.cursor`, `~/.gemini`, `~/.local/share/opencode`, `~/.ollama`, etc.).
   - Click **Start Scan** to import all local historical sessions into `~/.agentscope/agentscope.db` with live progress streaming.
   - *(Optional)* Click **Seed Demo** to try the interface with clearly tagged synthetic data (`measurement = "simulated"`), kept strictly separate from your real observations.

### 2. Daily Workflow & Global Controls
- **Live Watcher:** While AgentScope is running, the background `LiveMonitor` incrementally picks up new turns and sessions every few seconds. Use the **Live / Paused** button in the top toolbar to pause or resume monitoring anytime, or click **Scan** for an immediate incremental scan.
- **Persistent Global Filters:** Filter by **Today**, **Yesterday**, **7d**, **30d**, **Month**, **All time** (default), or **Custom** date range, plus **Agent**, **Model**, and **Project**. Every view and export uses the same filter semantics.
- **Command Palette (`⌘K` / `Ctrl+K`):** Jump to any page, search sessions/projects/models, trigger an incremental scan, or switch color themes (`Dark · Graphite Lime`, `Light · Ivory Sage`, `Nord`, `Dracula`).
- **Collapsible Sidebar (`[`):** Toggle compact icon-only mode. Primary views sit under **Observe** and **Analyze**; deep diagnostics, research, and settings sit inside the collapsible **Advanced** group.

### 3. Key Pages & Workflows
- **Overview (`/`):**
  - Displays total observed tokens, estimated API-equivalent value (strictly separated from actual billed spend and subscriptions), active days, longest streak, pricing coverage, and previous-period delta comparisons when a bounded date range is active.
  - Includes the **Expenditure & Volume Trajectory** chart (`Daily / Weekly / Monthly`), **Where Cost Originated** breakdown, log-scaled **Activity Calendar** (click any day for a drilldown drawer), and **Weekly Activity Heatmap** (weekday × local hour).
- **Agents (`/agents`) & Sessions (`/sessions`):**
  - Click any agent on `/agents` to jump directly into its full paginated session list.
  - In `/sessions`, search by session ID, model, or project, paginate across your complete history, and check **any two sessions** to compare them side by side (duration, requests, tool calls, tokens, and API-equivalent cost).
  - Open any session (`/sessions/<id>`) to inspect its cumulative token/cost curve, **Model Attribution & Switches**, **Largest Requests**, **Tool Categories**, subagent lanes, and per-event **Event Inspector**.
- **Costs & Subs (`/costs`) & Cost Explorer (`/explorer`):**
  - Track flat subscriptions separately from API-equivalent token valuations.
  - Inspect exact decimal formulas, rates per 1M tokens, effective dates, and source URLs down to individual turns in **Cost Explorer** or via the **Cost Microscope** drawer on Overview.
- **Coverage, Reconciliation & Backfill (`/data-quality`):**
  - Compare independent source session counts on disk against imported SQLite records per agent.
  - Click **Run Historical Backfill** to safely re-read older or newly added directories without deleting existing usage history.
  - Review the **Observed Model Pricing Audit** table sorted by token volume. If a model appears unpriced, map an alias override inline (**Map**) or add a custom rate in `/costs` and click **Reprice All**.
- **AI Wrapped (`/wrapped`):**
  - Switch between **All Time**, **Monthly**, and **Annual** summaries, choose from 4 themes (`Graphite Lime`, `Ivory Sage`, `Amber Night`, `Nord Frost`), optionally add a display name, keep **Hide projects** checked for privacy, and click **Export PNG (1200×630)** or **SVG**.
- **Reports Studio (`/reports`):**
  - Export reproducible **PDF** (selectable text), **Markdown**, **HTML**, **CSV**, **JSON**, and **ZIP** bundles (defaults to **Lifetime** and **Anonymize project names** enabled).
- **Personal Usage Budgets (`/settings`):**
  - Configure separate **Monthly API-Equiv Threshold (USD)** and **Monthly Actual Spend Threshold (USD)** values, add/remove custom log directories, toggle individual agents, or opt into local-only content inspection.

### 4. Headless / CLI-Only Workflow
Use AgentScope directly in your terminal or scripts (add `--json` to any command for structured output):

```zsh
agentscope doctor         # Check Python, Node, SQLite WAL, and adapter health
agentscope discover       # List detected local coding agents
agentscope scan           # Incremental scan of new local logs
agentscope backfill       # Safe full historical backfill + reprice
agentscope usage          # Usage summary (--today, --last 7d, or all-time)
agentscope reconcile      # Compare source sessions on disk vs SQLite database
agentscope models-audit   # Audit observed models and pricing coverage
agentscope integrity      # Verify zero duplicate records and zero rollup drift
agentscope reprice        # Recalculate API-equivalent costs and rebuild rollups
agentscope launch         # Launch full production web observatory
```

---

## Privacy & Security

- **Zero cloud uploads or telemetry.** Everything runs on `127.0.0.1` and persists to `~/.agentscope/agentscope.db`.
- **Read-only access:** Source logs and SQLite databases are opened with `mode=ro` and never modified.
- **No credential scanning:** `.ssh`, `.gnupg`, `.aws`, Keychain, cookies, `.env`, and `auth.json` are explicitly blocked.
- **Prompt privacy:** Raw prompts and source code are excluded by default unless local content inspection is explicitly enabled in Settings.

See [Privacy & Security Model](docs/privacy-and-security.md) and [Architecture](docs/architecture.md).

---

## Supported Platforms & Packaging

- **Verified Platforms:** macOS (Apple Silicon & Intel) and Linux via source/CLI installer (`bash scripts/install.sh`).
- **macOS Local App Bundle:** `bash scripts/build_macos_app.sh` builds an unsigned local `AgentScope.app` + `.zip` + `.sha256` under `dist/`. External distribution requires Apple Developer ID signing and notarization; see [Desktop Packaging](docs/desktop-packaging.md).

---

## Troubleshooting

- **Ports `4318` or `3000` already in use:** `agentscope launch` / `npm start` automatically probes and selects the next free loopback port and prints the URL.
- **Missing older sessions:** Run `agentscope backfill` (or click **Run Historical Backfill** in `/data-quality`).
- **Unpriced models:** Check `agentscope models-audit` or map an alias override / custom rate in `/data-quality` or `/costs`.

---

## Documentation & License

- [Scanner & Pricing Overhaul Handoff](SCANNER_PRICING_HANDOFF.md)
- [Token Accounting Reconciliation](docs/reconciliation.md)
- [Reproducible Benchmarks](docs/benchmarks.md)
- [Contributing Guide](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [MIT License](LICENSE)

# AgentScope

**Your entire AI coding life, measured.**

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

## CLI Examples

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

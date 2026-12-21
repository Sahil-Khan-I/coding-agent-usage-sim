# AgentScope

**A local-first AI coding agent scanner, profiler, and usage observatory.**

> Evolved from `coding-agent-usage-sim` (MIT License). All synthetic simulation utilities (`scripts/simulate.py`, `tests/test_simulation.py`) are preserved and cleanly separated (`measurement="simulated"`) from observed local telemetry (`measurement="observed"`).

## Key Capabilities

- **Local Discovery & Incremental Scanning**: Discovers installed coding agents across macOS, Linux, and Windows using read-only access and byte-offset/inode checkpoints (`Claude Code`, `Codex CLI`, `Gemini CLI`, `Hermes`, `Pi`, `Cursor`, `OpenCode`, `Antigravity`, `Cline`, `Roo Code`, `Kilo Code`, `Continue`, `GitHub Copilot`, `Windsurf`, `Aider`, `Amazon Q`, `OpenClaw`, `Amp`, `Kimi`, `Ollama`, `LM Studio`, `llama.cpp`, `vLLM`, `OpenRouter`, `LiteLLM`, `OpenAI-compatible JSONL`).
- **Unified Event Model & Deduplication**: Normalizes events with `null` preserved for unavailable measurements, prevents double counting of cached tokens, cumulative counters, forked sessions, and streamed chunks, and tracks provenance per event.
- **Interactive Observatory Web App (`apps/web`)**: Next.js App Router, strict TypeScript, Tailwind CSS, Motion, and Apache ECharts featuring:
  - Editorial Overview with global date/agent/model/project filters, daily/weekly/monthly resolution, hour-of-day heatmap, expandable insight formulas, and `Cmd/Ctrl + K` command palette
  - Request-level Cost Explorer (`/explorer`) with sorting, pagination, pricing provenance, and Markdown formula copy
  - Side-by-side Agent Comparison & verified 13-capability Compatibility Matrix
  - Interactive Session Explorer Profiler with nested subagent lanes, timeline zoom, cost-spike jump, and event inspector
  - Project Intelligence with privacy-safe aliases, exclusion controls, and optional read-only Git log correlation
  - Context Profiler with ECharts treemap, stacked context window chart, and inefficiency detectors
  - Cost Intelligence & Subscription Economics distinguishing actual billed spend, API-equivalent valuation, multi-subscription break-even/allocation, local inference, and simulated runs
  - Hybrid Model Substitution Simulator (with task-success evaluation metrics) & Local vs Cloud Hardware Economics (`/local`) with custom benchmark import
  - Data Quality & Coverage audit (`/data-quality`) surfacing missing fields, unknown models, and registry freshness
  - Research Workspace with anonymized CSV, JSON, and Apache Parquet exports (via DuckDB)
  - Multi-page ReportLab PDF, GitHub Markdown, HTML, customizable ZIP bundles, and privacy-safe Shareable SVG/PNG Cards (`/reports`)
- **Full CLI (`agentscope`)**: `discover`, `scan`, `status`, `usage`, `agents`, `sessions`, `projects`, `inspect`, `export`, `simulate`, `doctor`, `serve`, `reset`.

## Installation & Quick Start

### 1. Python Local Engine & CLI

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[analytics,dev]"

# Check adapters & database health
agentscope doctor

# Discover and incrementally scan supported local agents
agentscope discover
agentscope scan
agentscope usage --last 7d

# Start the local loopback API service (127.0.0.1:4318)
agentscope serve
```

### 2. Web Observatory (`apps/web`)

```bash
corepack pnpm install
corepack pnpm dev
```

Open `http://127.0.0.1:3000` (visit `/onboarding` for the guided consent and discovery wizard).

### 3. Legacy Synthetic Simulation (Zero Dependencies)

```bash
python3 -m unittest discover -s tests -v
python3 -m scripts.simulate --out-dir synthetic-report
```

## Testing & Verification

```bash
# Python unit & FastAPI integration tests
pytest -v

# Linting
ruff check scanner tests/unit tests/benchmarks

# TypeScript typecheck, Next.js build, and Vitest
corepack pnpm -r typecheck
corepack pnpm --filter @agentscope/web build
corepack pnpm --filter @agentscope/web test

# Reproducible SQLite WAL benchmarks
python -m tests.benchmarks.run_benchmarks --counts 10000 100000 1000000
```

## Documentation

- [Architecture & Repository Audit](docs/architecture.md)
- [Adapter Compatibility Matrix](docs/compatibility-matrix.md)
- [Adapter Development Guide](docs/adapter-sdk.md)
- [Privacy & Security Model](docs/privacy-and-security.md)
- [Reproducible Benchmarks](docs/benchmarks.md)

## License

[MIT License](LICENSE)

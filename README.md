# AgentScope

**A local-first AI coding agent scanner, profiler, and usage observatory.**

> Evolved from `coding-agent-usage-sim` (MIT License). All synthetic simulation utilities (`scripts/simulate.py`, `tests/test_simulation.py`) are preserved and cleanly separated (`measurement="simulated"`) from observed local telemetry (`measurement="observed"`).

## Quick Start (macOS / Linux)

First-time setup (creates `.venv`, installs Python + frontend deps, checks DB migrations & ports):

```zsh
cd /Users/sahil/Desktop/agent-tokens
bash scripts/bootstrap.sh
```

Start both the Python engine and the Next.js observatory with a single command (waits for `/api/health`, picks a free port automatically if `3000` or `4318` is busy, and stops both processes cleanly on `Ctrl+C`):

```zsh
cd /Users/sahil/Desktop/agent-tokens
node scripts/dev.mjs --open
```

Or via npm / corepack:

```zsh
cd /Users/sahil/Desktop/agent-tokens
npm run dev:open
```

Diagnose environment, dependencies, ports, Apple Silicon hardware, database integrity, and all 26 adapters:

```zsh
cd /Users/sahil/Desktop/agent-tokens
.venv/bin/python -m scanner.cli.main doctor
```

Incremental or safe full re-index from CLI:

```zsh
cd /Users/sahil/Desktop/agent-tokens
.venv/bin/python -m scanner.cli.main scan
.venv/bin/python -m scanner.cli.main scan --full
```

## Key Capabilities

- **Native-Style Shell (`apps/web`)**: Collapsible sidebar (`[` shortcut) grouped into **OBSERVE** (`Overview`, `Activity`, `Agents`, `Sessions`, `Projects`, `Models`), **UNDERSTAND** (`Context`, `Costs & Subs`, `Cost Explorer`, `Simulator`, `Local vs Cloud`, `Research`, `Notebooks`), and **MANAGE** (`Reports Studio`, `AI Wrapped`, `Data Sources`, `Data Quality`, `Settings`), plus `⌘K` command palette.
- **High-Speed SQLite WAL Engine (Schema v3)**: Non-null rollup counters reduce `1,000,000`-event cold overview queries from `9.25 s` to **`107 ms`** (`86.5×` faster) and real `162k`-event cold queries from `493 ms` to **`1.88 ms`**.
- **Verified Zero-Diff Token Accounting**: Codex CLI normalized deltas reconcile exactly (`0` token discrepancy across all 11 real local sessions; see [Reconciliation Report](docs/reconciliation.md)).
- **Interactive Analytics**: Activity Calendar with day drilldown drawer, Cost Microscope audit drawer with Markdown/JSON formula copy, Cost Category Waterfall, Request-level Cost Explorer, Apple Silicon hardware detection in `/local`, Live Activity Stream, Data Sources transparency, Reports Studio (selectable-text ReportLab PDFs, GitHub Markdown, HTML, CSV, ZIP), AI Wrapped recap slides, and Research Notebooks.

## Documentation

- [Architecture & Repository Audit](docs/architecture.md)
- [Token Accounting Reconciliation](docs/reconciliation.md)
- [Adapter Compatibility Matrix](docs/compatibility-matrix.md)
- [Reproducible Benchmarks (Before & After)](docs/benchmarks.md)
- [Native macOS Desktop Packaging Plan](docs/desktop-packaging.md)
- [Privacy & Security Model](docs/privacy-and-security.md)

## Testing

```zsh
.venv/bin/ruff check scanner tests/unit tests/benchmarks
.venv/bin/pytest -v
.venv/bin/python -m unittest discover -s tests -v
npm run typecheck
npm test
npm run build
```

## License

[MIT License](LICENSE)

# AgentScope

**A local-first AI coding agent scanner, profiler, and usage observatory.**

> Evolved from `coding-agent-usage-sim` (MIT License). All synthetic simulation utilities (`scripts/simulate.py`, `tests/test_simulation.py`) are preserved and cleanly separated (`measurement="simulated"`) from observed local telemetry (`measurement="observed"`).

## Quick Start (macOS / Linux)

Install Python 3.11 or 3.13, Node.js 22, and pnpm 10. Then clone the AgentScope branch and run setup.

```zsh
git clone --branch feat/agentscope-platform https://github.com/Sahil-Khan-I/coding-agent-usage-sim.git agentscope
cd agentscope
bash scripts/bootstrap.sh
```

From the repository root, start the Python engine and Next.js dashboard.

```zsh
npm run dev:open
```

The launcher prints the dashboard URL and opens it in your browser. If a default port is busy, use the URL printed in the terminal. Open **Onboarding** to load demo data or import usage from your installed agents. Press `Ctrl+C` to stop the launcher.

Run these commands to diagnose the local setup, import supported logs, and inspect recent usage.

```zsh
.venv/bin/python -m scanner.cli.main doctor
.venv/bin/python -m scanner.cli.main scan
.venv/bin/python -m scanner.cli.main usage --last 7d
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

Run these checks from the repository root after setup.

```zsh
.venv/bin/ruff check scanner tests/unit tests/benchmarks
.venv/bin/pytest -q
pnpm -r typecheck
npm --prefix apps/web test
npm --prefix apps/web run build
```

Generate a synthetic report in a temporary directory to try the CLI without importing agent logs.

```zsh
report_dir="$(mktemp -d)"
.venv/bin/python -m scripts.simulate --out-dir "$report_dir"
ls -lh "$report_dir"
```

For the browser walkthrough, run `npm start` in one terminal after building. Then run the following in a second terminal, using the dashboard URL printed by the launcher.

```zsh
npm --prefix apps/web exec -- playwright install chromium
AGENTSCOPE_WEB_URL=http://127.0.0.1:3000 npm --prefix apps/web run test:e2e
```

Playwright walks through 19 dashboard routes on desktop and checks the Overview, Sessions, and Simulator layouts on tablet and mobile. The session profiler check runs when the Sessions table has an entry. Screenshots are saved under `apps/web/test-results/`.

## License

[MIT License](LICENSE)

# Contributing to AgentScope

Thank you for contributing to AgentScope!

## Local Development Setup
```zsh
bash scripts/bootstrap.sh
```

## Code Quality & Test Gates
Before opening a pull request, verify all checks pass locally:
```zsh
.venv/bin/ruff check scanner tests/unit tests/benchmarks tests/test_overhaul_regression.py
.venv/bin/pytest -v
python3 -m unittest discover -s tests -v
npm --prefix apps/web test
npm --prefix apps/web run build
```

## Adding or Updating an Agent Adapter
1. Read [docs/adapter-sdk.md](docs/adapter-sdk.md) and [docs/privacy-and-security.md](docs/privacy-and-security.md).
2. Always open source SQLite databases with `open_sqlite_readonly()` (`file:...?mode=ro`).
3. Never fabricate unavailable metrics — leave unsupported fields `None` (`null`) and document them in `capabilities()`.
4. Add sanitized fixtures and regression tests under `tests/`.

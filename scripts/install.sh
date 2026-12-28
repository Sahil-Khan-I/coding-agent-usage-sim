#!/usr/bin/env bash
set -euo pipefail

# AgentScope one-command installer for macOS (Apple Silicon / Intel) and Linux.
# Usage: bash scripts/install.sh

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "Installing AgentScope v0.5.0 from $ROOT_DIR..."
bash "$ROOT_DIR/scripts/bootstrap.sh"

echo ""
echo "Building production web bundle..."
if command -v pnpm >/dev/null 2>&1; then
  pnpm --filter @agentscope/web build
else
  node "$ROOT_DIR/scripts/run-pm.mjs" --filter @agentscope/web build
fi

BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"
ln -sf "$ROOT_DIR/.venv/bin/agentscope" "$BIN_DIR/agentscope"

echo ""
echo "AgentScope installed!"
echo "  CLI binary linked at: $BIN_DIR/agentscope"
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  echo "  Add to your shell profile if needed: export PATH=\"\$HOME/.local/bin:\$PATH\""
fi
echo ""
echo "Launch AgentScope anytime with:"
echo "  agentscope launch"

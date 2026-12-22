#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "AgentScope Bootstrap"
echo "Workspace: $ROOT_DIR"
echo ""

check_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "ERROR: Missing required tool '$1'."
    exit 1
  fi
}

check_cmd python3
check_cmd node

PY_VER="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")')"
NODE_VER="$(node -v)"
echo "Python: $PY_VER"
echo "Node:   $NODE_VER"

if command -v pnpm >/dev/null 2>&1; then
  PM=(pnpm)
  echo "Package manager: pnpm ($(pnpm --version))"
elif command -v corepack >/dev/null 2>&1; then
  PM=(corepack pnpm)
  echo "Package manager: corepack pnpm ($(corepack pnpm --version))"
else
  echo "ERROR: Neither 'pnpm' nor 'corepack' was found. Install Node.js 20+ (which includes corepack) or pnpm."
  exit 1
fi

if [ ! -d ".venv" ]; then
  echo ""
  echo "Creating Python virtual environment (.venv)..."
  python3 -m venv .venv
fi

VENV_PY="$ROOT_DIR/.venv/bin/python"
if [ ! -x "$VENV_PY" ]; then
  VENV_PY="$ROOT_DIR/.venv/Scripts/python.exe"
fi

echo ""
echo "Installing Python dependencies into .venv..."
"$VENV_PY" -m pip install --upgrade pip >/dev/null
"$VENV_PY" -m pip install -e ".[analytics,dev]"

echo ""
echo "Installing frontend workspace dependencies..."
"${PM[@]}" install --frozen-lockfile || "${PM[@]}" install

echo ""
echo "Checking SQLite schema migrations (non-destructive)..."
"$VENV_PY" -m scanner.cli.main status

echo ""
echo "Checking default local ports (4318 API, 3000 Web)..."
node -e '
const net = require("net");
for (const [label, port] of [["API", 4318], ["Web", 3000]]) {
  const s = net.createServer();
  s.once("error", () => console.log(`  Port ${port} (${label}): in use (dev launcher will pick a free port automatically)`));
  s.once("listening", () => { s.close(); console.log(`  Port ${port} (${label}): available`); });
  s.listen(port, "127.0.0.1");
}
'

echo ""
echo "Bootstrap complete. Start AgentScope with:"
echo "  npm run dev"
echo "or:"
echo "  node scripts/dev.mjs --open"

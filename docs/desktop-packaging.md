# Native macOS Desktop Packaging Plan (Tauri Evaluation)

AgentScope already isolates filesystem access, SQLite persistence, and read-only log parsing inside `scanner/` behind a loopback HTTP API (`http://127.0.0.1:4318`), making it well-suited for lightweight Tauri packaging without rewriting the application.

## Architecture Fit
1. **Frontend Bundle:** Export `apps/web` statically (`output: 'export'` or local Next.js server sidecar) inside the Tauri WebView.
2. **Engine Sidecar:** Freeze `scanner/` via PyInstaller into an arm64 macOS sidecar binary spawned by Tauri's Rust host on startup with an ephemeral loopback port and per-session `X-AgentScope-Token`.
3. **Lifecycle & Shutdown:** Wait for `/api/health`, attach the WebView URL, and send `SIGTERM` on app quit so zero orphan processes remain.
4. **Data Directory:** Reuse `~/Library/Application Support/AgentScope/` (or `~/.agentscope/` when migrating an existing CLI database) with automatic `.bak-v*` backup before schema migrations.
5. **Native Capabilities:** Use Tauri dialog plugins for PDF/Markdown/ZIP save dialogs and custom log-folder picking (validated through `validate_custom_directory()`).

## Current Status
Today, `npm run dev` / `node scripts/dev.mjs --open` provides the single-command native-like local experience with automatic port collision recovery, backend health gating, and clean `Ctrl+C` shutdown of both processes without requiring a heavy desktop build toolchain.

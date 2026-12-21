# AgentScope Privacy & Security Architecture

AgentScope is a 100% local-first developer utility.

## What AgentScope Never Does
- Zero telemetry, analytics beacons, or cloud uploads by default.
- Never reads browser cookies, credential stores, Keychain/Credential Manager, `.env` secrets, SSH keys, or auth tokens.
- Never executes commands, scripts, or URLs found inside agent logs.
- Never modifies source agent log files or databases (files are opened read-only; SQLite databases use `file:...?mode=ro` URI mode).
- Never performs recursive scans of the entire home directory (`~/`). Only known application paths and explicit user-approved custom directories are inspected.

## What Is Collected Locally
By default, AgentScope stores only normalized telemetry metadata in its local SQLite database (`~/.agentscope/agentscope.db` or `--data-dir`):
- Event timestamps, durations (when measured), event types, and status codes
- Normalized agent ID, provider name, sanitized model identifier
- Token counts (input, output, cache read, cache write, reasoning) and pricing version
- Tool category and tool name (e.g. `bash`, `read_file`) without raw file contents or prompts
- Hashed project identifier + optional user-configured project alias

Raw prompt text or file snippets are **not** stored or displayed unless the user explicitly enables local-only content inspection.

## Local Service Hardening
- **Loopback only**: Binds to `127.0.0.1` by default.
- **Host & Origin validation**: Rejects requests with untrusted `Host` headers or cross-origin mutations from non-local origins.
- **Per-session local API token**: Optional/automatic `X-AgentScope-Token` header for state-mutating endpoints when running in service mode.
- **Path traversal & symlink escape prevention**: User-supplied paths and custom log directories are canonicalized (`Path.resolve(strict=False)`) and validated against symlink escapes and size limits.
- **Resource limits**: Maximum file size guards and streaming line readers protect against malformed or unbounded log lines.
- **Full deletion**: Users can purge all imported data via CLI (`agentscope reset`) or Settings UI.

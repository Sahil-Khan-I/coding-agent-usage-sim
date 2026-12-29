# Security Policy

## Reporting a Vulnerability
Please report security issues privately via GitHub Security Advisories on `Sahil-Khan-I/coding-agent-usage-sim` rather than opening a public issue.

## Security Guarantees
- **Local-first by default:** Binds exclusively to `127.0.0.1` with zero telemetry or cloud uploads.
- **Read-only source access:** Agent logs and SQLite databases are opened read-only (`file:...?mode=ro`).
- **Credential exclusion:** `.ssh`, `.gnupg`, `.aws`, `.kube`, Keychains, Cookies, `.env`, and `auth.json` are explicitly blocked in `scanner/security/guards.py`.
- **Origin & Host validation:** Rejects untrusted `Host` headers and cross-origin mutations.
- **Path traversal protection:** Custom directories are canonicalized and validated against symlink escapes.
- **Content privacy:** Raw prompts and source code are never persisted or exported by default.

See [docs/privacy-and-security.md](docs/privacy-and-security.md) for the complete architecture.

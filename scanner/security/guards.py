"""Security, privacy, path validation, and resource limit guards."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Iterable, Optional

DEFAULT_MAX_FILE_BYTES = 256 * 1024 * 1024  # 256 MiB per log file
DEFAULT_MAX_LINE_BYTES = 8 * 1024 * 1024    # 8 MiB per JSONL line

SENSITIVE_DIR_NAMES = frozenset({
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    "Keychains",
    "Cookies",
    "Passwords",
    "1Password",
})

SENSITIVE_FILE_PATTERNS = (
    re.compile(r"id_(rsa|ed25519|ecdsa|dsa)$", re.I),
    re.compile(r"\.(pem|key|p12|pfx|kdbx)$", re.I),
    re.compile(r"cookies(\.sqlite)?$", re.I),
    re.compile(r"credentials\.json$", re.I),
    re.compile(r"auth\.json$", re.I),
    re.compile(r"^\.env(\..+)?$", re.I),
)


def is_sensitive_path(path: Path) -> bool:
    for part in path.parts:
        if part in SENSITIVE_DIR_NAMES:
            return True
    name = path.name
    return any(pat.search(name) for pat in SENSITIVE_FILE_PATTERNS)


def safe_resolve_within(candidate: Path, allowed_roots: Iterable[Path]) -> Optional[Path]:
    """Resolve symlinks and verify candidate stays inside one of allowed_roots."""
    try:
        resolved = candidate.resolve(strict=False)
    except OSError:
        return None
    if is_sensitive_path(resolved):
        return None
    for root in allowed_roots:
        try:
            root_resolved = root.resolve(strict=False)
        except OSError:
            continue
        try:
            resolved.relative_to(root_resolved)
            return resolved
        except ValueError:
            continue
    return None


def validate_custom_directory(path_str: str, home: Optional[Path] = None) -> Path:
    """Validate a user-supplied custom log directory without allowing root or credential paths."""
    raw = Path(path_str).expanduser()
    resolved = raw.resolve(strict=False)
    if not resolved.exists() or not resolved.is_dir():
        raise ValueError("Directory does not exist or is not a directory")
    if is_sensitive_path(resolved):
        raise ValueError("Directory points to a restricted credential or system location")
    home_dir = (home or Path.home()).resolve(strict=False)
    if resolved == home_dir or resolved == Path(resolved.anchor):
        raise ValueError("Scanning the entire home directory or filesystem root is not permitted")
    return resolved


def hash_project_id(raw_path: str) -> str:
    normalized = raw_path.strip().rstrip("/\\")
    digest = hashlib.sha256(normalized.encode("utf-8", errors="ignore")).hexdigest()[:12]
    return f"proj_{digest}"


def safe_project_label(raw_path: Optional[str], alias: Optional[str] = None) -> Optional[str]:
    if alias:
        return alias
    if not raw_path:
        return None
    name = Path(raw_path.rstrip("/\\")).name
    if not name:
        return None
    return re.sub(r"[^a-zA-Z0-9._-]", "-", name)[:64]


def sanitize_model_label(model: Optional[str]) -> Optional[str]:
    m = (model or "").strip().lower()
    if not m or "synthetic" in m:
        return None
    if "/" in m:
        m = m.split("/")[-1]
    cleaned = re.sub(r"[^a-z0-9._:-]", "", m)[:64]
    return cleaned or None


def is_local_origin(origin: Optional[str]) -> bool:
    if not origin:
        return True
    return bool(re.match(r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$", origin.strip(), re.I))


def is_local_host(host: Optional[str]) -> bool:
    if not host:
        return True
    bare = host.split(":")[0].strip().lower()
    return bare in {"127.0.0.1", "localhost", "::1", "testserver"}


def get_data_dir(override: Optional[Path] = None) -> Path:
    if override is not None:
        p = override.expanduser().resolve(strict=False)
        p.mkdir(parents=True, exist_ok=True)
        return p
    env_dir = os.environ.get("AGENTSCOPE_DATA_DIR")
    if env_dir:
        p = Path(env_dir).expanduser().resolve(strict=False)
        p.mkdir(parents=True, exist_ok=True)
        return p
    p = Path.home() / ".agentscope"
    p.mkdir(parents=True, exist_ok=True)
    return p

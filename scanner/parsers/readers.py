"""Streaming, rotation-safe, corruption-tolerant local file and SQLite readers."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterator, Optional

from scanner.schemas import FileCheckpoint
from scanner.security.guards import DEFAULT_MAX_FILE_BYTES, DEFAULT_MAX_LINE_BYTES, is_sensitive_path


LOCAL_TZ = dt.datetime.now().astimezone().tzinfo


def parse_timestamp_iso(val: Any) -> Optional[str]:
    """Normalize timestamps (ISO strings, epoch seconds, epoch ms) into ISO-8601 UTC strings."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        if val <= 0:
            return None
        ts = val / 1000.0 if val > 1e11 else float(val)
        try:
            d = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc)
            return d.isoformat()
        except (ValueError, OSError, OverflowError):
            return None
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return None
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            d = dt.datetime.fromisoformat(s)
            if d.tzinfo is None:
                d = d.replace(tzinfo=dt.timezone.utc)
            return d.astimezone(dt.timezone.utc).isoformat()
        except ValueError:
            return None
    return None


def file_mtime_iso(path: Path) -> Optional[str]:
    try:
        return dt.datetime.fromtimestamp(path.stat().st_mtime, tz=dt.timezone.utc).isoformat()
    except OSError:
        return None


def open_sqlite_readonly(path: Path) -> Optional[sqlite3.Connection]:
    if not path.exists() or not path.is_file() or is_sensitive_path(path):
        return None
    try:
        return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2.0)
    except sqlite3.Error:
        return None


def safe_json_load(path: Path, max_bytes: int = 32 * 1024 * 1024) -> Any:
    if not path.exists() or not path.is_file() or is_sensitive_path(path):
        return None
    try:
        if path.stat().st_size > max_bytes:
            return None
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            return json.load(f)
    except Exception:
        return None


def stream_jsonl_incremental(
    path: Path,
    checkpoint: Optional[FileCheckpoint] = None,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_line_bytes: int = DEFAULT_MAX_LINE_BYTES,
) -> tuple[Iterator[tuple[int, dict[str, Any]]], FileCheckpoint, dict[str, int]]:
    """
    Incrementally read JSONL lines starting from checkpoint.byte_offset.
    Handles file truncation, inode rotation, partial trailing lines, and corrupted JSON.
    """
    stats = {"corrupted": 0, "skipped_oversize": 0}
    if not path.exists() or not path.is_file() or is_sensitive_path(path):
        empty_cp = FileCheckpoint(path=str(path))
        return iter(()), empty_cp, stats

    st = path.stat()
    if st.st_size > max_file_bytes:
        stats["skipped_oversize"] = 1
        cp = FileCheckpoint(
            path=str(path),
            inode=st.st_ino,
            size=st.st_size,
            mtime_ns=st.st_mtime_ns,
            byte_offset=st.st_size,
        )
        return iter(()), cp, stats

    start_offset = 0
    if checkpoint is not None:
        same_inode = checkpoint.inode is None or checkpoint.inode == st.st_ino
        not_truncated = st.st_size >= checkpoint.byte_offset
        if same_inode and not_truncated:
            start_offset = checkpoint.byte_offset

    if start_offset == st.st_size and checkpoint is not None and checkpoint.mtime_ns == st.st_mtime_ns:
        return iter(()), checkpoint, stats

    records: list[tuple[int, dict[str, Any]]] = []
    end_offset = start_offset
    with path.open("rb") as f:
        if start_offset > 0:
            f.seek(start_offset - 1)
            prev_byte = f.read(1)
            if prev_byte != b"\n":
                start_offset = 0
                end_offset = 0
                f.seek(0)
        else:
            f.seek(0)
        while True:
            line_start = f.tell()
            raw = f.readline()
            if not raw:
                break
            # Partial write without trailing newline: wait until next scan unless EOF settled?
            # If file was still being written without newline, don't advance past partial line.
            if not raw.endswith(b"\n"):
                end_offset = line_start
                # Try parsing anyway if complete JSON (many writers flush final line without \n)
                text_try = raw.decode("utf-8", errors="ignore").strip()
                if text_try:
                    try:
                        obj = json.loads(text_try)
                        if isinstance(obj, dict):
                            records.append((line_start, obj))
                            end_offset = f.tell()
                    except Exception:
                        # Likely a partial write in progress; leave offset at line_start
                        pass
                break

            end_offset = f.tell()
            if len(raw) > max_line_bytes:
                stats["corrupted"] += 1
                continue
            text = raw.decode("utf-8", errors="ignore").strip()
            if not text:
                continue
            try:
                obj = json.loads(text)
            except Exception:
                stats["corrupted"] += 1
                continue
            if isinstance(obj, dict):
                records.append((line_start, obj))
            else:
                stats["corrupted"] += 1

    new_cp = FileCheckpoint(
        path=str(path),
        inode=st.st_ino,
        size=st.st_size,
        mtime_ns=st.st_mtime_ns,
        byte_offset=end_offset,
        state=dict(checkpoint.state) if checkpoint else {},
    )
    return iter(records), new_cp, stats


def safe_count_entries(path: Path, dirs_only: bool = False, files_only: bool = False) -> int:
    if not path.exists() or not path.is_dir():
        return 0
    count = 0
    try:
        for entry in path.iterdir():
            if entry.name.startswith("."):
                continue
            if dirs_only and not entry.is_dir():
                continue
            if files_only and not entry.is_file():
                continue
            count += 1
    except OSError:
        return 0
    return count

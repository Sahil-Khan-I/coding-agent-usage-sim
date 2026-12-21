"""Adapter SDK protocol and shared classification helpers."""

from __future__ import annotations

import datetime as dt
import platform
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, Optional, Protocol, runtime_checkable

from scanner.schemas import (
    AdapterHealth,
    AgentCapabilities,
    AgentInstallation,
    ScanCheckpoint,
    UsageEvent,
)

TOOL_CATEGORY_MAP = {
    "bash": "shell",
    "exec": "shell",
    "exec_command": "shell",
    "shell": "shell",
    "shell_command": "shell",
    "js": "shell",
    "run_command": "shell",
    "run_terminal_cmd": "shell",
    "terminal": "shell",
    "write_stdin": "shell",
    "monitor": "shell",
    "execute_command": "shell",
    "edit": "file_edit",
    "multiedit": "file_edit",
    "write": "file_edit",
    "apply_patch": "file_edit",
    "edit_file": "file_edit",
    "write_file": "file_edit",
    "write_to_file": "file_edit",
    "replace_file_content": "file_edit",
    "multi_replace_file_content": "file_edit",
    "patch": "file_edit",
    "notebookedit": "file_edit",
    "read": "file_read",
    "read_file": "file_read",
    "view_file": "file_read",
    "glob": "search",
    "grep": "search",
    "ripgrep": "search",
    "find_by_name": "search",
    "grep_search": "search",
    "list_dir": "search",
    "ls": "search",
    "task": "subagent",
    "agent": "subagent",
    "delegate": "subagent",
    "invoke_subagent": "subagent",
    "spawn_agent": "subagent",
    "sendmessage": "subagent",
    "workflow": "subagent",
    "websearch": "web",
    "webfetch": "web",
    "search_web": "web",
    "browser": "web",
    "todowrite": "planning",
    "update_plan": "planning",
}


def classify_tool(name: str) -> str:
    if not name:
        return "other"
    low = name.lower()
    if low.startswith("mcp__") or low.startswith("mcp_"):
        return "mcp_tool"
    if low in TOOL_CATEGORY_MAP:
        return TOOL_CATEGORY_MAP[low]
    for k, v in TOOL_CATEGORY_MAP.items():
        if len(k) >= 4 and k in low:
            return v
    return "other"


def tool_category_to_event_type(category: str) -> str:
    if category == "file_read":
        return "file_read"
    if category == "file_edit":
        return "file_write"
    if category == "shell":
        return "command"
    return "tool_call"


@dataclass
class DiscoveryContext:
    home: Path = field(default_factory=Path.home)
    custom_dirs: list[Path] = field(default_factory=list)
    os_name: str = field(default_factory=lambda: {"Darwin": "macOS"}.get(platform.system(), platform.system()))
    env: dict[str, str] = field(default_factory=dict)


@dataclass
class ScanOptions:
    opt_in_content: bool = False
    excluded_project_ids: set[str] = field(default_factory=set)
    cutoff_days: Optional[int] = None


@dataclass
class ScanResult:
    events: list[UsageEvent] = field(default_factory=list)
    checkpoint: Optional[ScanCheckpoint] = None
    files_examined: int = 0
    unsupported_records: int = 0
    corrupted_records: int = 0


@runtime_checkable
class AgentAdapter(Protocol):
    id: str
    name: str
    version: str

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        ...

    def capabilities(self, installation: AgentInstallation) -> AgentCapabilities:
        ...

    def scan(
        self,
        installation: AgentInstallation,
        checkpoint: Optional[ScanCheckpoint] = None,
        options: Optional[ScanOptions] = None,
    ) -> Iterator[UsageEvent] | ScanResult:
        ...

    def health_check(self, ctx: Optional[DiscoveryContext] = None) -> AdapterHealth:
        ...


def now_utc_iso() -> str:
    return dt.datetime.now(tz=dt.timezone.utc).isoformat()

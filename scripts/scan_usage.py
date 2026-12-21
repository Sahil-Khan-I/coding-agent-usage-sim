#!/usr/bin/env python3
"""
Coding Agent Usage Report: a zero-network, privacy-first local scanner.

Reads only counters and timestamps from the local logs of coding agents
(Claude Code, Codex, Cursor, Gemini CLI, Hermes, Pi, OpenClaw and others)
and writes one self-contained HTML report, plus the same numbers as JSON.

It never writes out prompts, responses, code, file paths, project or
repository names, skill / MCP / plugin names, usernames, hostnames or emails.
Prompt text is only checked in memory to tell a real prompt from a tool
result or system message; it is never stored. Standard library only, and it
makes no network requests.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import os
import platform
import re
import sqlite3
import urllib.parse
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

VERSION = "0.3.1"
DEFAULT_RECIPIENT = "hr@kylon.io"
LOCAL_TZ = dt.datetime.now().astimezone().tzinfo

# Tool names are reduced to these generic categories; names are never written out.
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
    "edit": "file_edit",
    "multiedit": "file_edit",
    "write": "file_edit",
    "apply_patch": "file_edit",
    "edit_file": "file_edit",
    "write_file": "file_edit",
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

TOOL_CATEGORY_LABEL = {
    "shell": "Shell commands",
    "file_read": "File reads",
    "file_edit": "File edits",
    "search": "Code search",
    "subagent": "Sub-agents",
    "mcp_tool": "MCP tools",
    "web": "Web",
    "planning": "Planning",
    "other": "Other",
}

# Public API list prices, USD per 1M tokens: (input, output, cache read, cache write).
# Matched by substring, most specific first. Used only to estimate what the same
# usage would cost at API prices; subscription plans pay far less.
MODEL_PRICES: List[Tuple[str, Tuple[float, float, float, float]]] = [
    ("fable-5-2", (8.00, 40.00, 0.20, 10.00)),
    ("mythos-5-2", (8.00, 40.00, 0.20, 10.00)),
    ("fable", (10.00, 50.00, 1.00, 12.50)),
    ("mythos", (10.00, 50.00, 1.00, 12.50)),
    ("opus-5-5", (4.00, 20.00, 0.20, 5.00)),
    ("opus", (5.00, 25.00, 0.50, 6.25)),
    ("sonnet-5-5", (2.00, 10.00, 0.10, 2.50)),
    ("sonnet-5", (2.00, 10.00, 0.20, 2.50)),
    ("sonnet", (3.00, 15.00, 0.30, 3.75)),
    ("haiku-5-5", (0.10, 0.50, 0.01, 0.125)),
    ("haiku", (1.00, 5.00, 0.10, 1.25)),
]
# Models without a list price above are estimated at their tier's rate.
TIER_FALLBACK_PRICES = {
    "frontier": (5.00, 25.00, 0.50, 6.25),
    "standard": (2.00, 10.00, 0.20, 2.50),
    "light": (0.30, 1.50, 0.03, 0.40),
}
TIER_LABEL = {"frontier": "Frontier", "standard": "Standard", "light": "Light"}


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


def classify_provider(model: str) -> str:
    m = (model or "").lower()
    if not m or m in ("unknown", "default", "auto"):
        return "unknown"
    if any(k in m for k in ("claude", "opus", "sonnet", "haiku", "fable", "mythos", "luna")):
        return "anthropic"
    if "gpt" in m or re.match(r"^o[134](-|$)", m) or "codex" in m:
        return "openai"
    if "gemini" in m:
        return "google"
    if "glm" in m or "zhipu" in m or "bigmodel" in m:
        return "zhipu"
    if "kimi" in m or "moonshot" in m:
        return "moonshot"
    if "deepseek" in m:
        return "deepseek"
    if "qwen" in m:
        return "qwen"
    if "minimax" in m:
        return "minimax"
    return "other"


def classify_model_tier(model: str) -> str:
    m = (model or "").lower()
    if any(k in m for k in ("haiku", "luna", "flash", "mini", "nano", "lite", "small", "spark")):
        return "light"
    if any(k in m for k in ("fable", "mythos", "opus", "gpt-6", "o3-pro", "gpt-5-pro", "-pro", "ultra")):
        return "frontier"
    return "standard"


def price_for(model: str) -> Tuple[Tuple[float, float, float, float], bool]:
    m = (model or "").lower()
    for key, prices in MODEL_PRICES:
        if key in m:
            return prices, True
    return TIER_FALLBACK_PRICES[classify_model_tier(m)], False


def estimate_gtv_usd(
    model: str,
    inp: int = 0,
    out: int = 0,
    cache_read: int = 0,
    cache_write: int = 0,
    reasoning: int = 0,
) -> float:
    """API-equivalent cost. `reasoning` is billed at the output rate; pass 0 when the
    provider already counts reasoning inside output tokens (OpenAI / Codex do)."""
    (p_in, p_out, p_cr, p_cw), _ = price_for(model)
    return (
        inp * p_in
        + (out + reasoning) * p_out
        + cache_read * p_cr
        + cache_write * p_cw
    ) / 1_000_000.0


def sanitize_model_label(model: str) -> str:
    """Keep only safe model names; strip custom orgs/URLs/paths."""
    m = (model or "").strip().lower()
    if not m or "synthetic" in m:
        return ""
    if "/" in m:
        m = m.split("/")[-1]
    m = re.sub(r"[^a-z0-9._-]", "", m)[:48]
    return m


def parse_timestamp(val: Any) -> Optional[dt.datetime]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        if val <= 0:
            return None
        ts = val / 1000.0 if val > 1e11 else float(val)
        try:
            return dt.datetime.fromtimestamp(ts, tz=LOCAL_TZ)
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
            return d.astimezone(LOCAL_TZ)
        except ValueError:
            pass
    return None


def file_mtime_utc(path: Path) -> Optional[dt.datetime]:
    try:
        return dt.datetime.fromtimestamp(path.stat().st_mtime, tz=LOCAL_TZ)
    except OSError:
        return None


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


def safe_json_load(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            return json.load(f)
    except Exception:
        return None


def count_toml_sections(path: Path, prefix: str) -> int:
    if not path.exists() or not path.is_file():
        return 0
    pat = re.compile(r"^\s*\[{1,2}\s*" + re.escape(prefix) + r"(?:[.\s\]])")
    cnt = 0
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                if pat.match(line):
                    cnt += 1
    except OSError:
        return 0
    return cnt


def detect_custom_provider_from_env_dict(env_dict: Any) -> Optional[str]:
    if not isinstance(env_dict, dict):
        return None
    for k, v in env_dict.items():
        if not isinstance(v, str):
            continue
        if "URL" in k.upper() or "HOST" in k.upper() or "MODEL" in k.upper():
            low = v.lower()
            if "bigmodel" in low or "zhipu" in low or "glm" in low:
                return "zhipu-glm"
            if "moonshot" in low or "kimi" in low:
                return "moonshot-kimi"
            if "deepseek" in low:
                return "deepseek"
            if "minimax" in low:
                return "minimax"
            if "openrouter" in low:
                return "openrouter"
    return None


def percentile(values: List[float], p: float) -> float:
    if not values:
        return 0.0
    xs = sorted(values)
    idx = (len(xs) - 1) * p
    lo = int(idx)
    hi = min(lo + 1, len(xs) - 1)
    frac = idx - lo
    return xs[lo] * (1 - frac) + xs[hi] * frac


class AgentStats:
    def __init__(self, agent_id: str, display_name: str, data_quality: str):
        self.agent_id = agent_id
        self.display_name = display_name
        self.data_quality = data_quality
        self.detected = False
        self.active_days_30d: Set[str] = set()
        self.active_days_90d: Set[str] = set()

        # Daily 30d breakdown
        self.daily_turns_30d: Counter[str] = Counter()
        self.daily_user_msgs_30d: Counter[str] = Counter()
        self.daily_tokens_30d: Counter[str] = Counter()
        self.daily_gtv_30d: defaultdict[str, float] = defaultdict(float)

        # Session & message counters
        self.sessions_30d = 0
        self.sessions_90d = 0
        self.archived_sessions_count = 0
        self.user_msgs_30d = 0
        self.user_msgs_90d = 0
        self.turns_30d = 0
        self.turns_90d = 0
        self.tool_calls_30d = 0
        self.tool_calls_90d = 0
        self.tool_categories_30d: Counter[str] = Counter()

        # Token & GTV counters
        self.tokens_30d: Counter[str] = Counter()
        self.tokens_90d: Counter[str] = Counter()
        self.gtv_30d_usd = 0.0
        self.gtv_90d_usd = 0.0

        # Model breakdown (30d)
        self.model_turns_30d: Counter[str] = Counter()
        self.model_tokens_30d: Counter[str] = Counter()
        self.model_gtv_30d: defaultdict[str, float] = defaultdict(float)
        self.providers_90d: Counter[str] = Counter()

        # Complexity telemetry (30d)
        self.thinking_turns_30d = 0
        self.thinking_eligible_turns_30d = 0
        self.high_effort_turns_30d = 0
        self.effort_reported_turns_30d = 0
        self.deep_context_turns_30d = 0  # >= 100k context tokens
        self.context_eligible_turns_30d = 0
        self.session_tool_counts_30d: List[int] = []
        self.session_turn_counts_30d: List[int] = []
        self.session_multi_tool_cats_30d: List[int] = []

        # Customization & projects
        self.distinct_projects = 0
        self.skills_count = 0
        self.mcp_servers_count = 0
        self.hooks_count = 0
        self.plugins_or_agents_count = 0
        self.notes: List[str] = []

        # Added in 0.3: interactive vs scripted use, 90-day prompts, complexity inputs
        self.daily_user_msgs_90d: Counter[str] = Counter()
        self.prompts_by_mode_30d: Counter[str] = Counter()
        self.sessions_by_mode_30d: Counter[str] = Counter()
        self.context_sizes_30d: List[int] = []
        self.session_orch_flags_30d: List[bool] = []
        self.default_effort = ""

    def add_day(self, d: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> Tuple[bool, bool]:
        day = d.astimezone(LOCAL_TZ).date()
        in_90 = day >= cutoff_90.date()
        in_30 = day >= cutoff_30.date()
        day_str = day.isoformat()
        if in_90:
            self.active_days_90d.add(day_str)
        if in_30:
            self.active_days_30d.add(day_str)
        return in_30, in_90

    def to_dict(self) -> Dict[str, Any]:
        in_30 = self.tokens_30d["input"]
        out_30 = self.tokens_30d["output"]
        cr_30 = self.tokens_30d["cache_read"]
        cw_30 = self.tokens_30d["cache_write"]
        rs_30 = self.tokens_30d["reasoning"]
        total_30 = in_30 + out_30 + cr_30 + cw_30  # reasoning is part of output
        denom_30 = in_30 + cr_30 + cw_30
        cache_ratio_30 = round(cr_30 / denom_30, 3) if denom_30 > 0 else None

        total_90 = sum(v for k, v in self.tokens_90d.items() if k != "reasoning")
        thinking_rate = (
            round(self.thinking_turns_30d / self.thinking_eligible_turns_30d, 3)
            if self.thinking_eligible_turns_30d > 0
            else None
        )

        return {
            "agent": self.agent_id,
            "display_name": self.display_name,
            "detected": self.detected,
            "data_quality": self.data_quality,
            "active_days_30d": len(self.active_days_30d),
            "active_days_90d": len(self.active_days_90d),
            "sessions_30d": self.sessions_30d,
            "sessions_90d": self.sessions_90d,
            "archived_sessions_count": self.archived_sessions_count,
            "user_messages_30d": self.user_msgs_30d,
            "prompts_by_mode_30d": dict(self.prompts_by_mode_30d),
            "sessions_by_mode_30d": dict(self.sessions_by_mode_30d),
            "default_effort": self.default_effort or None,
            "user_messages_90d": self.user_msgs_90d,
            "assistant_turns_30d": self.turns_30d,
            "assistant_turns_90d": self.turns_90d,
            "tool_calls_30d": self.tool_calls_30d,
            "tool_calls_90d": self.tool_calls_90d,
            "tool_categories_30d": dict(self.tool_categories_30d.most_common(8)),
            "tokens_30d": {
                "total": total_30,
                "input": in_30,
                "output": out_30,
                "cache_read": cr_30,
                "cache_write": cw_30,
                "reasoning": rs_30,
                "cache_hit_ratio": cache_ratio_30,
            } if total_30 > 0 else None,
            "tokens_90d_total": total_90 if total_90 > 0 else None,
            "gtv_30d_usd": round(self.gtv_30d_usd, 2) if self.gtv_30d_usd > 0 else None,
            "gtv_90d_usd": round(self.gtv_90d_usd, 2) if self.gtv_90d_usd > 0 else None,
            "thinking_turn_rate_30d": thinking_rate,
            "top_models_30d": dict(self.model_turns_30d.most_common(6)),
            "provider_families_90d": dict(self.providers_90d.most_common(6)),
            "distinct_projects": self.distinct_projects,
            "customization": {
                "skills": self.skills_count,
                "mcp_servers": self.mcp_servers_count,
                "hooks": self.hooks_count,
                "plugins_or_agents": self.plugins_or_agents_count,
            },
            "notes": self.notes,
        }


# Claude Code entrypoints that mean the agent was driven by a script or the SDK
# rather than by a person in the terminal / IDE / desktop app.
CC_AUTOMATED_ENTRYPOINT_HINTS = ("sdk", "exec", "headless", "action", "github")
# User-role lines that are not prompts typed by a person.
CC_NON_PROMPT_PREFIXES = (
    "<command-",
    "<local-command",
    "<system-reminder>",
    "<task-notification>",
    "[Request interrupted",
    "Caveat: The messages below",
)


def cc_mode(entrypoint: Any) -> str:
    e = str(entrypoint or "").lower()
    return "automated" if any(k in e for k in CC_AUTOMATED_ENTRYPOINT_HINTS) else "interactive"


def cc_is_prompt(obj: Dict[str, Any], msg: Dict[str, Any]) -> bool:
    """True for a real prompt; False for tool results, sub-agent briefs, slash-command
    wrappers, reminders, interruptions and compaction summaries. Text is inspected
    in memory only and never stored."""
    if obj.get("isMeta") or obj.get("isCompactSummary") or obj.get("isSidechain"):
        return False
    content = msg.get("content")
    has_attachment = False
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts: List[str] = []
        for b in content:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            if bt == "tool_result":
                return False
            if bt == "text":
                parts.append(str(b.get("text") or ""))
            elif bt in ("image", "document"):
                has_attachment = True
        text = " ".join(parts)
    else:
        return False
    s = text.lstrip()
    if not s:
        return has_attachment
    return not s.startswith(CC_NON_PROMPT_PREFIXES)


def scan_claude_code(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("claude_code", "Claude Code", "full_telemetry")
    root = home / ".claude"
    claude_json = home / ".claude.json"
    if not root.exists() and not claude_json.exists():
        return st
    st.detected = True

    projects_dir = root / "projects"
    st.distinct_projects = safe_count_entries(projects_dir, dirs_only=True)
    st.skills_count = safe_count_entries(root / "skills")
    st.plugins_or_agents_count = safe_count_entries(root / "agents") + safe_count_entries(root / "commands")
    installed_plugins = safe_json_load(root / "plugins" / "installed_plugins.json")
    if isinstance(installed_plugins, dict):
        plugs = installed_plugins.get("plugins", installed_plugins)
        if isinstance(plugs, (dict, list)):
            st.plugins_or_agents_count += len(plugs)

    settings = safe_json_load(root / "settings.json")
    if isinstance(settings, dict):
        hooks = settings.get("hooks")
        if isinstance(hooks, dict):
            st.hooks_count += sum(len(v) if isinstance(v, list) else 1 for v in hooks.values())
        mcp = settings.get("mcpServers")
        if isinstance(mcp, dict):
            st.mcp_servers_count += len(mcp)
        routed = detect_custom_provider_from_env_dict(settings.get("env"))
        if routed:
            st.providers_90d[routed] += 1
        eff = str(settings.get("effortLevel") or "").lower()
        if eff in ("low", "medium", "high", "xhigh", "max"):
            st.default_effort = eff
    cj = safe_json_load(claude_json)
    if isinstance(cj, dict) and isinstance(cj.get("mcpServers"), dict):
        st.mcp_servers_count = max(st.mcp_servers_count, len(cj["mcpServers"]))

    if not projects_dir.exists():
        return st

    # Resuming or forking a session copies its earlier lines into a new file, so
    # every count below is de-duplicated across files: lines by uuid, model
    # responses by message id, tool calls by tool-use id.
    seen_lines: Set[str] = set()
    seen_tools: Set[str] = set()
    msg_usage: Dict[str, List[Any]] = {}  # id -> [day, in_30, model, main_chain, in, out, cr, cw]
    thinking_msgs: Set[str] = set()
    sessions: Dict[str, Dict[str, Any]] = {}

    files = [(p, False) for p in projects_dir.glob("*/*.jsonl")]
    files += [(p, True) for p in projects_dir.glob("*/*/subagents/*.jsonl")]
    files.sort(key=lambda x: file_mtime_utc(x[0]) or now)

    for jf, is_sub in files:
        mtime = file_mtime_utc(jf)
        if mtime and mtime < cutoff_90:
            continue
        sess_key = jf.parent.parent.name if is_sub else jf.stem
        try:
            with jf.open("r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if '"assistant"' not in line and '"user"' not in line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    t = obj.get("type")
                    if t not in ("user", "assistant"):
                        continue
                    msg = obj.get("message")
                    if not isinstance(msg, dict):
                        continue
                    ts = parse_timestamp(obj.get("timestamp"))
                    if not ts:
                        continue
                    uid = obj.get("uuid")
                    if uid:
                        if uid in seen_lines:
                            continue
                        seen_lines.add(uid)
                    day = ts.date()
                    if day < cutoff_90.date():
                        continue
                    in_30 = day >= cutoff_30.date()
                    day_str = day.isoformat()
                    sess = sessions.setdefault(
                        sess_key,
                        {"in30": False, "in90": False, "mode": None, "tools": 0, "cats": set(), "orch": False},
                    )
                    side = is_sub or bool(obj.get("isSidechain"))

                    if t == "user":
                        if is_sub or not cc_is_prompt(obj, msg):
                            continue
                        mode = cc_mode(obj.get("entrypoint"))
                        st.add_day(ts, cutoff_30, cutoff_90)
                        sess["in90"] = True
                        sess["mode"] = sess["mode"] or mode
                        st.user_msgs_90d += 1
                        st.daily_user_msgs_90d[day_str] += 1
                        if in_30:
                            sess["in30"] = True
                            st.user_msgs_30d += 1
                            st.daily_user_msgs_30d[day_str] += 1
                            st.prompts_by_mode_30d[mode] += 1
                        continue

                    # assistant line
                    if not is_sub:
                        st.add_day(ts, cutoff_30, cutoff_90)
                        sess["in90"] = True
                        sess["mode"] = sess["mode"] or cc_mode(obj.get("entrypoint"))
                        if in_30:
                            sess["in30"] = True
                    model_raw = str(msg.get("model") or "")
                    if "synthetic" in model_raw.lower():
                        continue
                    mid = msg.get("id") or uid
                    content = msg.get("content")
                    if isinstance(content, list):
                        for b in content:
                            if not isinstance(b, dict):
                                continue
                            bt = b.get("type")
                            if bt in ("thinking", "redacted_thinking"):
                                if mid:
                                    thinking_msgs.add(mid)
                            elif bt == "tool_use":
                                tid = b.get("id")
                                if tid:
                                    if tid in seen_tools:
                                        continue
                                    seen_tools.add(tid)
                                st.tool_calls_90d += 1
                                if in_30:
                                    cat = classify_tool(str(b.get("name") or ""))
                                    st.tool_calls_30d += 1
                                    st.tool_categories_30d[cat] += 1
                                    sess["tools"] += 1
                                    sess["cats"].add(cat)
                                    if cat in ("subagent", "mcp_tool"):
                                        sess["orch"] = True
                    if not mid:
                        continue
                    usage = msg.get("usage") if isinstance(msg.get("usage"), dict) else {}
                    vals = [
                        int(usage.get("input_tokens") or 0),
                        int(usage.get("output_tokens") or 0),
                        int(usage.get("cache_read_input_tokens") or 0),
                        int(usage.get("cache_creation_input_tokens") or 0),
                    ]
                    rec = msg_usage.get(mid)
                    if rec is None:
                        msg_usage[mid] = [day_str, in_30, sanitize_model_label(model_raw), not side] + vals
                    else:
                        # streamed responses repeat usage on every content line; keep the largest
                        for i, v in enumerate(vals):
                            rec[4 + i] = max(rec[4 + i], v)
        except OSError:
            continue

    main_turns_30: Set[str] = set()
    for mid, (day_str, in_30, model, main_chain, inp, out, cr, cw) in msg_usage.items():
        cost = estimate_gtv_usd(model, inp, out, cr, cw, 0)
        tot = inp + out + cr + cw
        st.turns_90d += 1
        st.tokens_90d["input"] += inp
        st.tokens_90d["output"] += out
        st.tokens_90d["cache_read"] += cr
        st.tokens_90d["cache_write"] += cw
        st.gtv_90d_usd += cost
        if model:
            st.providers_90d[classify_provider(model)] += 1
        if not in_30:
            continue
        st.turns_30d += 1
        st.daily_turns_30d[day_str] += 1
        st.tokens_30d["input"] += inp
        st.tokens_30d["output"] += out
        st.tokens_30d["cache_read"] += cr
        st.tokens_30d["cache_write"] += cw
        st.gtv_30d_usd += cost
        st.daily_tokens_30d[day_str] += tot
        st.daily_gtv_30d[day_str] += cost
        if model:
            st.model_turns_30d[model] += 1
            st.model_tokens_30d[model] += tot
            st.model_gtv_30d[model] += cost
        if main_chain:
            main_turns_30.add(mid)
            ctx = inp + cr + cw
            if ctx > 0:
                st.context_sizes_30d.append(ctx)

    st.thinking_eligible_turns_30d = len(main_turns_30)
    st.thinking_turns_30d = len(main_turns_30 & thinking_msgs)

    for s in sessions.values():
        if s["in90"]:
            st.sessions_90d += 1
        if s["in30"]:
            st.sessions_30d += 1
            st.sessions_by_mode_30d[s["mode"] or "interactive"] += 1
            st.session_tool_counts_30d.append(s["tools"])
            st.session_multi_tool_cats_30d.append(len(s["cats"]))
            st.session_orch_flags_30d.append(bool(s["orch"]))
    return st


def scan_codex(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("codex", "Codex CLI", "full_telemetry")
    root = home / ".codex"
    if not root.exists():
        return st
    st.detected = True

    st.skills_count = safe_count_entries(root / "skills")
    cfg = root / "config.toml"
    st.mcp_servers_count = count_toml_sections(cfg, "mcp_servers")
    st.hooks_count = count_toml_sections(cfg, "hooks")
    try:
        m_eff = re.search(r'^\s*model_reasoning_effort\s*=\s*"(\w+)"', cfg.read_text(encoding="utf-8", errors="ignore"), re.M) if cfg.exists() else None
        if m_eff and m_eff.group(1).lower() in ("minimal", "low", "medium", "high", "xhigh", "max"):
            st.default_effort = m_eff.group(1).lower()
    except OSError:
        pass

    arch_dir = root / "archived_sessions"
    date_re = re.compile(r"(\d{4}-\d{2}-\d{2})")
    if arch_dir.exists():
        for af in arch_dir.iterdir():
            if not af.is_file():
                continue
            st.archived_sessions_count += 1
            m = date_re.search(af.name)
            if m:
                d = parse_timestamp(m.group(1) + "T00:00:00Z")
                if d:
                    in_30, in_90 = st.add_day(d, cutoff_30, cutoff_90)
                    if in_90:
                        st.sessions_90d += 1
                    if in_30:
                        st.sessions_30d += 1

    sessions_dir = root / "sessions"
    project_hashes: Set[str] = set()
    if sessions_dir.exists():
        for jf in sessions_dir.rglob("*.jsonl"):
            mtime = file_mtime_utc(jf)
            if mtime and mtime < cutoff_90:
                continue
            session_has_30 = False
            session_has_90 = False
            session_model = ""
            max_totals = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning": 0}
            prev_total_sum = 0
            session_latest_ts: Optional[dt.datetime] = mtime
            sess_tools_30 = 0
            sess_turns_30 = 0
            sess_cats_30: Set[str] = set()
            session_mode = "interactive"
            um_events: List[Tuple[str, bool, bool]] = []
            um_items: List[Tuple[str, bool, bool]] = []

            try:
                with jf.open("r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if (
                            '"turn_context"' not in line
                            and '"token_count"' not in line
                            and '"response_item"' not in line
                            and '"user_message"' not in line
                            and '"session_meta"' not in line
                        ):
                            continue
                        try:
                            obj = json.loads(line)
                        except Exception:
                            continue
                        ts = parse_timestamp(obj.get("timestamp"))
                        if ts:
                            session_latest_ts = ts
                            in_30, in_90 = st.add_day(ts, cutoff_30, cutoff_90)
                            if in_90:
                                session_has_90 = True
                            if in_30:
                                session_has_30 = True
                        else:
                            in_30 = bool(session_latest_ts and session_latest_ts.date() >= cutoff_30.date())
                            in_90 = bool(session_latest_ts and session_latest_ts.date() >= cutoff_90.date())
                        day_str = (session_latest_ts or now).date().isoformat()

                        t = obj.get("type")
                        p = obj.get("payload")
                        if not isinstance(p, dict):
                            continue

                        if t == "session_meta":
                            orig = str(p.get("originator") or p.get("source") or "").lower()
                            if any(k in orig for k in ("exec", "sdk", "mcp", "api")):
                                session_mode = "automated"
                        elif t == "event_msg" and p.get("type") == "user_message":
                            # the prompt a person (or script) actually sent (older Codex versions)
                            um_events.append((day_str, in_30, in_90))
                        elif t == "turn_context":
                            cwd = p.get("cwd")
                            if isinstance(cwd, str) and cwd:
                                project_hashes.add(hashlib.sha256(cwd.encode()).hexdigest()[:12])
                            if p.get("model"):
                                session_model = sanitize_model_label(str(p["model"]))
                                if session_model:
                                    if in_90:
                                        st.providers_90d[classify_provider(session_model)] += 1
                                    if in_30:
                                        st.model_turns_30d[session_model] += 1
                            ef = str(p.get("effort") or "").lower()
                            if in_30 and ef:
                                st.effort_reported_turns_30d += 1
                                if ef in ("high", "xhigh", "max"):
                                    st.high_effort_turns_30d += 1

                        elif t == "response_item":
                            pt = p.get("type")
                            if pt == "message" and p.get("role") == "user":
                                # newer Codex versions log prompts only here; skip injected context blocks
                                texts = [str(b.get("text") or "") for b in (p.get("content") or []) if isinstance(b, dict)]
                                head = " ".join(texts).lstrip()
                                if head and not head.startswith(("<", "# AGENTS.md")):
                                    um_items.append((day_str, in_30, in_90))
                            elif pt == "message" and p.get("role") == "assistant":
                                if in_90:
                                    st.turns_90d += 1
                                if in_30:
                                    st.turns_30d += 1
                                    sess_turns_30 += 1
                                    st.thinking_eligible_turns_30d += 1
                                    st.daily_turns_30d[day_str] += 1
                            elif pt == "reasoning":
                                if in_30:
                                    st.thinking_turns_30d += 1
                            elif pt in ("function_call", "custom_tool_call"):
                                if in_90:
                                    st.tool_calls_90d += 1
                                if in_30:
                                    st.tool_calls_30d += 1
                                    sess_tools_30 += 1
                                    cat = classify_tool(str(p.get("name", "")))
                                    st.tool_categories_30d[cat] += 1
                                    sess_cats_30.add(cat)

                        elif t == "event_msg" and p.get("type") == "token_count":
                            info = p.get("info")
                            if isinstance(info, dict):
                                last_u = info.get("last_token_usage")
                                if in_30 and isinstance(last_u, dict):
                                    l_ctx = int(last_u.get("input_tokens") or 0)
                                    if l_ctx > 0:
                                        st.context_sizes_30d.append(l_ctx)
                                        st.context_eligible_turns_30d += 1
                                        if l_ctx >= 100_000:
                                            st.deep_context_turns_30d += 1
                                tot = info.get("total_token_usage")
                                if isinstance(tot, dict):
                                    inp = int(tot.get("input_tokens") or 0)
                                    out = int(tot.get("output_tokens") or 0)
                                    cr = int(tot.get("cached_input_tokens") or 0)
                                    cw = int(tot.get("cache_write_input_tokens") or 0)
                                    rs = int(tot.get("reasoning_output_tokens") or 0)
                                    uncached_inp = max(0, inp - cr)
                                    cur_sum = uncached_inp + out + cr + cw
                                    if cur_sum > prev_total_sum:
                                        delta_inp = max(0, uncached_inp - max_totals["input"])
                                        delta_out = max(0, out - max_totals["output"])
                                        delta_cr = max(0, cr - max_totals["cache_read"])
                                        delta_cw = max(0, cw - max_totals["cache_write"])
                                        delta_rs = max(0, rs - max_totals["reasoning"])
                                        delta_tot = delta_inp + delta_out + delta_cr + delta_cw
                                        delta_cost = estimate_gtv_usd(session_model, delta_inp, delta_out, delta_cr, delta_cw, 0)
                                        # Totals come from the same per-step deltas as the daily and per-model
                                        # numbers, so they always add up: each step is priced at its own model
                                        # and only steps inside the window count.
                                        deltas = {"input": delta_inp, "output": delta_out, "cache_read": delta_cr,
                                                  "cache_write": delta_cw, "reasoning": delta_rs}
                                        if in_90:
                                            for k, v in deltas.items():
                                                st.tokens_90d[k] += v
                                            st.gtv_90d_usd += delta_cost
                                        if in_30:
                                            for k, v in deltas.items():
                                                st.tokens_30d[k] += v
                                            st.gtv_30d_usd += delta_cost
                                            st.daily_tokens_30d[day_str] += delta_tot
                                            st.daily_gtv_30d[day_str] += delta_cost
                                            if session_model:
                                                st.model_tokens_30d[session_model] += delta_tot
                                                st.model_gtv_30d[session_model] += delta_cost
                                        prev_total_sum = cur_sum
                                    max_totals["input"] = max(max_totals["input"], uncached_inp)
                                    max_totals["output"] = max(max_totals["output"], out)
                                    max_totals["cache_read"] = max(max_totals["cache_read"], cr)
                                    max_totals["cache_write"] = max(max_totals["cache_write"], cw)
                                    max_totals["reasoning"] = max(max_totals["reasoning"], rs)
            except OSError:
                continue

            for day_s, p_in30, p_in90 in (um_events or um_items):
                if p_in90:
                    st.user_msgs_90d += 1
                    st.daily_user_msgs_90d[day_s] += 1
                if p_in30:
                    st.user_msgs_30d += 1
                    st.daily_user_msgs_30d[day_s] += 1
                    st.prompts_by_mode_30d[session_mode] += 1

            if session_has_90:
                st.sessions_90d += 1
            if session_has_30:
                st.sessions_30d += 1
                st.session_tool_counts_30d.append(sess_tools_30)
                st.session_turn_counts_30d.append(sess_turns_30)
                st.session_multi_tool_cats_30d.append(len(sess_cats_30))
                st.session_orch_flags_30d.append(bool(sess_cats_30 & {"subagent", "mcp_tool"}))
                st.sessions_by_mode_30d[session_mode] += 1

    # Clamp Codex thinking turns to eligible turns (Codex can emit multiple reasoning items per assistant message)
    st.thinking_turns_30d = min(st.thinking_turns_30d, st.thinking_eligible_turns_30d)
    st.distinct_projects = len(project_hashes)
    if st.archived_sessions_count > 0:
        st.notes.append(f"{st.archived_sessions_count} compressed archived sessions counted by date metadata")
    return st


def scan_hermes(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("hermes", "Hermes", "full_telemetry")
    root = home / ".hermes"
    if not root.exists():
        return st
    st.detected = True

    st.skills_count = safe_count_entries(root / "skills")
    st.plugins_or_agents_count = safe_count_entries(root / "plugins", dirs_only=True)
    # Find primary + profile state.db files (exclude state-snapshots to prevent double counting)
    db_paths: List[Path] = []
    if (root / "state.db").exists():
        db_paths.append(root / "state.db")
    profiles_dir = root / "profiles"
    if profiles_dir.exists():
        for prof in profiles_dir.iterdir():
            cand = prof / "state.db"
            if prof.is_dir() and cand.exists():
                db_paths.append(cand)

    proj_hashes: Set[str] = set()
    seen_session_ids: Set[str] = set()

    for db in db_paths:
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            cur = con.cursor()
            tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "sessions" not in tables:
                con.close()
                continue

            s_cols = {r[1] for r in cur.execute("PRAGMA table_info(sessions)").fetchall()}
            want = [
                "id", "model", "started_at", "last_activity_at", "message_count", "tool_call_count",
                "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
                "reasoning_tokens", "estimated_cost_usd", "actual_cost_usd", "cwd",
            ]
            sel = [c if c in s_cols else f"NULL AS {c}" for c in want]
            sess_in_30: Set[str] = set()
            for row in cur.execute(f"SELECT {', '.join(sel)} FROM sessions"):
                (
                    sid, model, started_at, last_act, msg_cnt, tc_cnt,
                    inp, out, cr, cw, rs, est_cost, act_cost, cwd,
                ) = row
                if sid in seen_session_ids:
                    continue
                seen_session_ids.add(str(sid))
                ts = parse_timestamp(last_act) or parse_timestamp(started_at)
                if not ts:
                    continue
                in_30, in_90 = st.add_day(ts, cutoff_30, cutoff_90)
                if not in_90:
                    continue
                if cwd:
                    proj_hashes.add(hashlib.sha256(str(cwd).encode()).hexdigest()[:12])
                day_str = ts.date().isoformat()
                model_clean = sanitize_model_label(str(model or ""))
                inp = int(inp or 0)
                out = int(out or 0)
                cr = int(cr or 0)
                cw = int(cw or 0)
                rs = int(rs or 0)
                tot = inp + out + cr + cw + rs
                cost = float(act_cost or est_cost or 0.0)
                if cost <= 0 and tot > 0:
                    cost = estimate_gtv_usd(model_clean, inp, out, cr, cw, rs)
                tc = int(tc_cnt or 0)

                st.sessions_90d += 1
                st.tool_calls_90d += tc
                st.tokens_90d["input"] += inp
                st.tokens_90d["output"] += out
                st.tokens_90d["cache_read"] += cr
                st.tokens_90d["cache_write"] += cw
                st.tokens_90d["reasoning"] += rs
                st.gtv_90d_usd += cost
                if model_clean:
                    st.providers_90d[classify_provider(model_clean)] += 1

                if in_30:
                    sess_in_30.add(str(sid))
                    st.sessions_30d += 1
                    st.tool_calls_30d += tc
                    st.tokens_30d["input"] += inp
                    st.tokens_30d["output"] += out
                    st.tokens_30d["cache_read"] += cr
                    st.tokens_30d["cache_write"] += cw
                    st.tokens_30d["reasoning"] += rs
                    st.gtv_30d_usd += cost
                    st.daily_tokens_30d[day_str] += tot
                    st.daily_gtv_30d[day_str] += cost
                    st.session_tool_counts_30d.append(tc)
                    if model_clean:
                        st.model_tokens_30d[model_clean] += tot
                        st.model_gtv_30d[model_clean] += cost
                        st.model_turns_30d[model_clean] += max(1, int(msg_cnt or 1) // 2)

            if "messages" in tables:
                m_cols = {r[1] for r in cur.execute("PRAGMA table_info(messages)").fetchall()}
                m_sel = [
                    c if c in m_cols else f"NULL AS {c}"
                    for c in ("session_id", "role", "tool_name", "timestamp", "reasoning", "reasoning_content")
                ]
                sess_cats: Dict[str, Set[str]] = defaultdict(set)
                sess_turns: Counter[str] = Counter()
                for sid, role, tool_name, mts, reas, reas_c in cur.execute(f"SELECT {', '.join(m_sel)} FROM messages"):
                    ts = parse_timestamp(mts)
                    if not ts:
                        continue
                    in_30, in_90 = st.add_day(ts, cutoff_30, cutoff_90)
                    if not in_90:
                        continue
                    day_str = ts.date().isoformat()
                    if role == "user":
                        st.user_msgs_90d += 1
                        if in_30:
                            st.user_msgs_30d += 1
                            st.daily_user_msgs_30d[day_str] += 1
                    elif role == "assistant":
                        st.turns_90d += 1
                        if in_30:
                            st.turns_30d += 1
                            st.daily_turns_30d[day_str] += 1
                            st.thinking_eligible_turns_30d += 1
                            sess_turns[str(sid)] += 1
                            if reas or reas_c:
                                st.thinking_turns_30d += 1
                    if tool_name and in_30:
                        cat = classify_tool(str(tool_name))
                        st.tool_categories_30d[cat] += 1
                        sess_cats[str(sid)].add(cat)
                for sid in sess_in_30:
                    st.session_turn_counts_30d.append(sess_turns.get(sid, 0))
                    st.session_multi_tool_cats_30d.append(len(sess_cats.get(sid, set())))
            con.close()
        except Exception:
            continue

    st.distinct_projects = len(proj_hashes)
    return st


def scan_pi(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("pi", "Pi", "full_telemetry")
    roots = [home / ".pi", home / ".config" / "pi", home / ".local" / "share" / "pi"]
    existing = [r for r in roots if r.exists()]
    if not existing:
        return st
    st.detected = True

    agent_dir = home / ".pi" / "agent"
    st.plugins_or_agents_count = safe_count_entries(agent_dir / "extensions")
    mcp_cache = safe_json_load(agent_dir / "mcp-cache.json")
    if isinstance(mcp_cache, dict):
        servers = mcp_cache.get("servers", mcp_cache)
        if isinstance(servers, dict):
            st.mcp_servers_count = len(servers)

    sess_dir = agent_dir / "sessions"
    proj_hashes: Set[str] = set()
    if sess_dir.exists():
        for jf in sess_dir.rglob("*.jsonl"):
            mtime = file_mtime_utc(jf)
            if mtime and mtime < cutoff_90:
                continue
            session_has_30 = False
            session_has_90 = False
            sess_tools_30 = 0
            sess_turns_30 = 0
            sess_cats_30: Set[str] = set()
            try:
                with jf.open("r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        try:
                            obj = json.loads(line)
                        except Exception:
                            continue
                        ts = parse_timestamp(obj.get("timestamp")) or mtime
                        if not ts:
                            continue
                        in_30, in_90 = st.add_day(ts, cutoff_30, cutoff_90)
                        if not in_90:
                            continue
                        session_has_90 = True
                        if in_30:
                            session_has_30 = True
                        day_str = ts.date().isoformat()
                        t = obj.get("type")
                        if t == "session" and obj.get("cwd"):
                            proj_hashes.add(hashlib.sha256(str(obj["cwd"]).encode()).hexdigest()[:12])
                        elif t == "message" and isinstance(obj.get("message"), dict):
                            m = obj["message"]
                            role = m.get("role")
                            if role == "user":
                                st.user_msgs_90d += 1
                                if in_30:
                                    st.user_msgs_30d += 1
                                    st.daily_user_msgs_30d[day_str] += 1
                            elif role == "assistant":
                                st.turns_90d += 1
                                model_clean = sanitize_model_label(str(m.get("model") or ""))
                                if model_clean:
                                    st.providers_90d[classify_provider(model_clean)] += 1
                                if in_30:
                                    st.turns_30d += 1
                                    sess_turns_30 += 1
                                    st.daily_turns_30d[day_str] += 1
                                    st.thinking_eligible_turns_30d += 1
                                    if model_clean:
                                        st.model_turns_30d[model_clean] += 1
                                    tl = str(m.get("thinkingLevel") or "").lower()
                                    if tl and tl not in ("off", "none", "0"):
                                        st.thinking_turns_30d += 1
                                        st.effort_reported_turns_30d += 1
                                        if tl in ("high", "xhigh", "max"):
                                            st.high_effort_turns_30d += 1
                                usage = m.get("usage")
                                if isinstance(usage, dict):
                                    inp = int(usage.get("input") or 0)
                                    out = int(usage.get("output") or 0)
                                    cr = int(usage.get("cacheRead") or 0)
                                    cw = int(usage.get("cacheWrite") or 0)
                                    rs = int(usage.get("reasoning") or 0)
                                    tot = inp + out + cr + cw + rs
                                    cost_obj = usage.get("cost")
                                    if isinstance(cost_obj, dict):
                                        cost = float(cost_obj.get("total") or 0.0)
                                    elif isinstance(cost_obj, (int, float)):
                                        cost = float(cost_obj)
                                    else:
                                        cost = 0.0
                                    if cost <= 0 and tot > 0:
                                        cost = estimate_gtv_usd(model_clean, inp, out, cr, cw, rs)
                                    st.tokens_90d["input"] += inp
                                    st.tokens_90d["output"] += out
                                    st.tokens_90d["cache_read"] += cr
                                    st.tokens_90d["cache_write"] += cw
                                    st.tokens_90d["reasoning"] += rs
                                    st.gtv_90d_usd += cost
                                    if in_30:
                                        st.tokens_30d["input"] += inp
                                        st.tokens_30d["output"] += out
                                        st.tokens_30d["cache_read"] += cr
                                        st.tokens_30d["cache_write"] += cw
                                        st.tokens_30d["reasoning"] += rs
                                        st.gtv_30d_usd += cost
                                        st.daily_tokens_30d[day_str] += tot
                                        st.daily_gtv_30d[day_str] += cost
                                        if model_clean:
                                            st.model_tokens_30d[model_clean] += tot
                                            st.model_gtv_30d[model_clean] += cost
                                content = m.get("content")
                                if isinstance(content, list):
                                    for blk in content:
                                        if isinstance(blk, dict) and blk.get("type") in ("toolCall", "tool_use"):
                                            st.tool_calls_90d += 1
                                            if in_30:
                                                st.tool_calls_30d += 1
                                                sess_tools_30 += 1
                                                cat = classify_tool(str(blk.get("name", "")))
                                                st.tool_categories_30d[cat] += 1
                                                sess_cats_30.add(cat)
            except OSError:
                continue
            if session_has_90:
                st.sessions_90d += 1
            if session_has_30:
                st.sessions_30d += 1
                st.session_tool_counts_30d.append(sess_tools_30)
                st.session_turn_counts_30d.append(sess_turns_30)
                st.session_multi_tool_cats_30d.append(len(sess_cats_30))
    st.distinct_projects = len(proj_hashes)
    return st


def scan_openclaw(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("openclaw", "OpenClaw", "session_metadata")
    roots = [home / ".openclaw", home / ".clawdbot", home / ".moltbot"]
    existing = [r for r in roots if r.exists()]
    if not existing:
        return st
    st.detected = True
    for r in existing:
        st.skills_count += safe_count_entries(r / "skills")
        cfg = safe_json_load(r / "openclaw.json") or safe_json_load(r / "config.json")
        if isinstance(cfg, dict) and isinstance(cfg.get("mcpServers"), dict):
            st.mcp_servers_count += len(cfg["mcpServers"])
        for jf in r.rglob("*.jsonl"):
            mtime = file_mtime_utc(jf)
            if mtime and mtime >= cutoff_90:
                in_30, in_90 = st.add_day(mtime, cutoff_30, cutoff_90)
                if in_90:
                    st.sessions_90d += 1
                if in_30:
                    st.sessions_30d += 1
    return st


def scan_cursor(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("cursor", "Cursor", "session_metadata")
    dot_cursor = home / ".cursor"
    app_support_candidates = [
        home / "Library" / "Application Support" / "Cursor" / "User",
        home / ".config" / "Cursor" / "User",
        Path(os.environ.get("APPDATA", "")) / "Cursor" / "User" if os.environ.get("APPDATA") else Path("/nonexistent"),
    ]
    user_dir = next((p for p in app_support_candidates if p.exists()), None)
    if not dot_cursor.exists() and not user_dir:
        return st
    st.detected = True

    st.skills_count = safe_count_entries(dot_cursor / "skills") + safe_count_entries(dot_cursor / "skills-cursor")
    st.distinct_projects = safe_count_entries(dot_cursor / "projects", dirs_only=True)
    mcp_json = safe_json_load(dot_cursor / "mcp.json")
    if isinstance(mcp_json, dict) and isinstance(mcp_json.get("mcpServers"), dict):
        st.mcp_servers_count = len(mcp_json["mcpServers"])
    hooks_json = safe_json_load(dot_cursor / "hooks.json")
    if isinstance(hooks_json, dict) and isinstance(hooks_json.get("hooks"), dict):
        st.hooks_count = sum(len(v) if isinstance(v, list) else 1 for v in hooks_json["hooks"].values())

    ai_db = dot_cursor / "ai-tracking" / "ai-code-tracking.db"
    if ai_db.exists():
        try:
            con = sqlite3.connect(f"file:{ai_db}?mode=ro", uri=True)
            cur = con.cursor()
            for row in cur.execute("SELECT timestamp, model FROM ai_code_hashes"):
                ts = parse_timestamp(row[0])
                if ts:
                    in_30, in_90 = st.add_day(ts, cutoff_30, cutoff_90)
                    mc = sanitize_model_label(str(row[1] or ""))
                    if in_90:
                        st.turns_90d += 1
                        if mc:
                            st.providers_90d[classify_provider(mc)] += 1
                    if in_30:
                        st.turns_30d += 1
                        if mc:
                            st.model_turns_30d[mc] += 1
            for row in cur.execute("SELECT updatedAt, model FROM conversation_summaries"):
                ts = parse_timestamp(row[0])
                if ts:
                    in_30, in_90 = st.add_day(ts, cutoff_30, cutoff_90)
                    if in_90:
                        st.sessions_90d += 1
                    if in_30:
                        st.sessions_30d += 1
            con.close()
        except Exception:
            pass

    if user_dir:
        vscdb = user_dir / "globalStorage" / "state.vscdb"
        if vscdb.exists():
            try:
                con = sqlite3.connect(f"file:{vscdb}?mode=ro", uri=True)
                cur = con.cursor()
                for key, val in cur.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'"):
                    try:
                        obj = json.loads(val) if isinstance(val, str) else {}
                    except Exception:
                        continue
                    ts = parse_timestamp(obj.get("lastUpdatedAt") or obj.get("createdAt"))
                    if ts:
                        in_30, in_90 = st.add_day(ts, cutoff_30, cutoff_90)
                        if in_90:
                            st.sessions_90d += 1
                        if in_30:
                            st.sessions_30d += 1
                con.close()
            except Exception:
                pass
    st.notes.append("Cursor stores local session/config metadata without exact token totals")
    return st


def scan_gemini_cli(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("gemini_cli", "Gemini CLI", "full_telemetry")
    root = home / ".gemini"
    tmp_dir = root / "tmp"
    chats = list(tmp_dir.glob("*/chats/*.json")) if tmp_dir.exists() else []
    settings_path = root / "settings.json"
    if not chats and not settings_path.exists():
        return st
    st.detected = True

    settings = safe_json_load(settings_path)
    if isinstance(settings, dict) and isinstance(settings.get("mcpServers"), dict):
        st.mcp_servers_count = len(settings["mcpServers"])

    project_hashes: Set[str] = set()
    for cf in chats:
        mtime = file_mtime_utc(cf)
        if mtime and mtime < cutoff_90:
            continue
        obj = safe_json_load(cf)
        if not isinstance(obj, dict):
            continue
        ph = obj.get("projectHash")
        if isinstance(ph, str) and ph:
            project_hashes.add(ph[:12])
        session_has_30 = False
        session_has_90 = False
        sess_tools_30 = 0
        sess_turns_30 = 0
        sess_cats_30: Set[str] = set()
        for msg in obj.get("messages", []):
            if not isinstance(msg, dict):
                continue
            ts = parse_timestamp(msg.get("timestamp")) or mtime
            if not ts:
                continue
            in_30, in_90 = st.add_day(ts, cutoff_30, cutoff_90)
            if not in_90:
                continue
            session_has_90 = True
            if in_30:
                session_has_30 = True
            day_str = ts.date().isoformat()
            if msg.get("type") == "user":
                st.user_msgs_90d += 1
                if in_30:
                    st.user_msgs_30d += 1
                    st.daily_user_msgs_30d[day_str] += 1
            elif msg.get("type") == "gemini":
                st.turns_90d += 1
                mc = sanitize_model_label(str(msg.get("model") or ""))
                if in_30:
                    st.turns_30d += 1
                    sess_turns_30 += 1
                    st.thinking_eligible_turns_30d += 1
                    st.daily_turns_30d[day_str] += 1
                if mc:
                    st.providers_90d[classify_provider(mc)] += 1
                    if in_30:
                        st.model_turns_30d[mc] += 1
                toks = msg.get("tokens")
                if isinstance(toks, dict):
                    inp = int(toks.get("input") or 0)
                    out = int(toks.get("output") or 0)
                    cr = int(toks.get("cached") or 0)
                    th = int(toks.get("thoughts") or 0)
                    uncached = max(0, inp - cr)
                    tot = uncached + out + cr + th
                    cost = estimate_gtv_usd(mc, uncached, out, cr, 0, th)
                    st.tokens_90d["input"] += uncached
                    st.tokens_90d["output"] += out
                    st.tokens_90d["cache_read"] += cr
                    st.tokens_90d["reasoning"] += th
                    st.gtv_90d_usd += cost
                    if in_30:
                        st.tokens_30d["input"] += uncached
                        st.tokens_30d["output"] += out
                        st.tokens_30d["cache_read"] += cr
                        st.tokens_30d["reasoning"] += th
                        st.gtv_30d_usd += cost
                        st.daily_tokens_30d[day_str] += tot
                        st.daily_gtv_30d[day_str] += cost
                        if mc:
                            st.model_tokens_30d[mc] += tot
                            st.model_gtv_30d[mc] += cost
                        if th > 0:
                            st.thinking_turns_30d += 1
                        if inp > 0:
                            st.context_eligible_turns_30d += 1
                            if inp >= 100_000:
                                st.deep_context_turns_30d += 1
                tcs = msg.get("toolCalls")
                if isinstance(tcs, list):
                    for tc in tcs:
                        st.tool_calls_90d += 1
                        if in_30:
                            st.tool_calls_30d += 1
                            sess_tools_30 += 1
                            if isinstance(tc, dict):
                                cat = classify_tool(str(tc.get("name", "")))
                                st.tool_categories_30d[cat] += 1
                                sess_cats_30.add(cat)
        if session_has_90:
            st.sessions_90d += 1
        if session_has_30:
            st.sessions_30d += 1
            st.session_tool_counts_30d.append(sess_tools_30)
            st.session_turn_counts_30d.append(sess_turns_30)
            st.session_multi_tool_cats_30d.append(len(sess_cats_30))
    st.distinct_projects = len(project_hashes)
    return st


def scan_antigravity(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("antigravity", "Antigravity CLI", "session_metadata")
    root = home / ".gemini" / "antigravity-cli"
    desktop = home / ".gemini" / "antigravity"
    if not (root / "conversation_summaries.db").is_file() and (desktop / "conversation_summaries.db").is_file():
        root = desktop
        st.display_name = "Antigravity (desktop)"
        st.notes.append("Conversation summary metadata only; steps are not exact prompt or tool-call counts")
    if not root.exists():
        return st
    st.detected = True
    st.skills_count = safe_count_entries(root / "skills")
    db = root / "conversation_summaries.db"
    if db.exists():
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            cur = con.cursor()
            proj_hashes: Set[str] = set()
            for row in cur.execute("SELECT last_modified_time, step_count, project_id FROM conversation_summaries"):
                ts = parse_timestamp(row[0])
                steps = int(row[1] or 0)
                if row[2]:
                    proj_hashes.add(hashlib.sha256(str(row[2]).encode()).hexdigest()[:12])
                if ts:
                    in_30, in_90 = st.add_day(ts, cutoff_30, cutoff_90)
                    if in_90:
                        st.sessions_90d += 1
                        st.turns_90d += steps
                    if in_30:
                        st.sessions_30d += 1
                        st.turns_30d += steps
                        st.daily_turns_30d[ts.date().isoformat()] += steps
            st.distinct_projects = len(proj_hashes)
            con.close()
        except Exception:
            pass
    return st


def scan_opencode(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("opencode", "OpenCode", "session_metadata")
    data_dir = home / ".local" / "share" / "opencode"
    cfg_dir = home / ".config" / "opencode"
    if not data_dir.exists() and not cfg_dir.exists():
        return st
    st.detected = True
    st.skills_count = safe_count_entries(cfg_dir / "skills") + safe_count_entries(cfg_dir / "skill")
    for db_name in ("opencode.db", "storage.db"):
        db = data_dir / db_name
        if db.exists():
            try:
                con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
                cur = con.cursor()
                tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "session" in tables:
                    for row in cur.execute("SELECT time_updated FROM session"):
                        ts = parse_timestamp(row[0])
                        if ts:
                            in_30, in_90 = st.add_day(ts, cutoff_30, cutoff_90)
                            if in_90:
                                st.sessions_90d += 1
                            if in_30:
                                st.sessions_30d += 1
                con.close()
            except Exception:
                pass
    storage_sess = data_dir / "storage" / "session"
    if storage_sess.exists():
        for jf in storage_sess.rglob("*.json"):
            mtime = file_mtime_utc(jf)
            if mtime and mtime >= cutoff_90:
                in_30, in_90 = st.add_day(mtime, cutoff_30, cutoff_90)
                if in_90:
                    st.sessions_90d += 1
                if in_30:
                    st.sessions_30d += 1
    return st


def scan_kimi_code(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("kimi_code", "Kimi CLI / Kimi Code", "session_metadata")
    roots = [home / ".kimi", home / ".kimi-code"]
    existing = [r for r in roots if r.exists()]
    if not existing:
        return st
    st.detected = True
    st.providers_90d["moonshot-kimi"] += 1
    for r in existing:
        cfg = r / "config.toml"
        st.hooks_count += count_toml_sections(cfg, "hooks")
        st.mcp_servers_count += count_toml_sections(cfg, "mcp")
        st.skills_count += safe_count_entries(r / "skills")
        sess_dir = r / "sessions"
        if sess_dir.exists():
            for jf in list(sess_dir.rglob("*.jsonl")) + list(sess_dir.rglob("*.json")):
                mtime = file_mtime_utc(jf)
                if mtime and mtime >= cutoff_90:
                    in_30, in_90 = st.add_day(mtime, cutoff_30, cutoff_90)
                    if in_90:
                        st.sessions_90d += 1
                    if in_30:
                        st.sessions_30d += 1
    return st


def scan_glm_and_compat(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> AgentStats:
    st = AgentStats("glm_openclaude", "GLM / OpenClaude", "config_only")
    roots = [home / ".openclaude", home / ".codegeex", home / ".zhipu"]
    existing = [r for r in roots if r.exists()]
    if not existing:
        return st
    st.detected = True
    for r in existing:
        s = safe_json_load(r / "settings.json")
        if isinstance(s, dict):
            hooks = s.get("hooks")
            if isinstance(hooks, dict):
                st.hooks_count += sum(len(v) if isinstance(v, list) else 1 for v in hooks.values())
            routed = detect_custom_provider_from_env_dict(s.get("env"))
            if routed:
                st.providers_90d[routed] += 1
    return st


def scan_other_agents(home: Path, now: dt.datetime, cutoff_30: dt.datetime, cutoff_90: dt.datetime) -> List[AgentStats]:
    results: List[AgentStats] = []

    ws = AgentStats("windsurf", "Windsurf", "config_only")
    ws_root = home / ".codeium" / "windsurf"
    if ws_root.exists() or (home / ".windsurf").exists():
        ws.detected = True
        mcp = safe_json_load(ws_root / "mcp_config.json")
        if isinstance(mcp, dict) and isinstance(mcp.get("mcpServers"), dict):
            ws.mcp_servers_count = len(mcp["mcpServers"])
        results.append(ws)

    amp = AgentStats("amp", "Amp", "session_metadata")
    amp_threads = home / ".local" / "share" / "amp" / "threads"
    if amp_threads.exists() or (home / ".amp").exists():
        amp.detected = True
        if amp_threads.exists():
            for f in amp_threads.iterdir():
                mtime = file_mtime_utc(f)
                if mtime and mtime >= cutoff_90:
                    in_30, in_90 = amp.add_day(mtime, cutoff_30, cutoff_90)
                    if in_90:
                        amp.sessions_90d += 1
                    if in_30:
                        amp.sessions_30d += 1
        results.append(amp)

    vscode_gs_candidates = [
        home / "Library" / "Application Support" / "Code" / "User" / "globalStorage",
        home / ".config" / "Code" / "User" / "globalStorage",
    ]
    for gs in vscode_gs_candidates:
        if not gs.exists():
            continue
        for ext_id, aid, label in [
            ("saoudrizwan.claude-dev", "cline", "Cline"),
            ("rooveterinaryinc.roo-cline", "roo_code", "Roo Code"),
        ]:
            ext_dir = gs / ext_id
            if ext_dir.exists():
                st = AgentStats(aid, label, "session_metadata")
                st.detected = True
                tasks_dir = ext_dir / "tasks"
                if tasks_dir.exists():
                    for td in tasks_dir.iterdir():
                        mtime = file_mtime_utc(td)
                        if mtime and mtime >= cutoff_90:
                            in_30, in_90 = st.add_day(mtime, cutoff_30, cutoff_90)
                            if in_90:
                                st.sessions_90d += 1
                            if in_30:
                                st.sessions_30d += 1
                results.append(st)
        break

    return results


def compute_longest_streak(day_strs: Set[str]) -> int:
    if not day_strs:
        return 0
    days = sorted(dt.date.fromisoformat(d) for d in day_strs)
    best = cur = 1
    for i in range(1, len(days)):
        if (days[i] - days[i - 1]).days == 1:
            cur += 1
            best = max(best, cur)
        else:
            cur = 1
    return best


def median(values: List[float]) -> float:
    return percentile([float(v) for v in values], 0.5) if values else 0.0


# Reference points: a signal at or above its reference counts as full marks.
COMPLEXITY_SIGNALS = [
    # key, label, reference, unit
    ("steps_per_prompt", "Agent steps per prompt", 20.0, "x"),
    ("long_session_share", "Sessions with 30+ agent steps", 0.50, "%"),
    ("thinking_share", "Responses with extended thinking", 0.80, "%"),
    ("orchestration_share", "Sessions using sub-agents or MCP tools", 0.30, "%"),
    ("median_context", "Median context per model call", 150_000.0, "tokens"),
]
COMPLEXITY_LEVELS = [
    (75, "Complex, long-running agent work"),
    (50, "Multi-step agent work"),
    (25, "Guided coding with an agent"),
    (0, "Light use: questions and small edits"),
]


def compute_task_complexity(detected: List[AgentStats], summary: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic 0-100 estimate of how demanding the delegated work is, from
    five counters. Each signal is scored against a stated reference point."""
    prompts = summary["total_user_messages_30d"]
    tool_calls = summary["total_tool_calls_30d"]
    sess_tools: List[int] = []
    orch_flags: List[bool] = []
    ctx_sizes: List[int] = []
    think_num = think_den = 0
    efforts: Dict[str, str] = {}
    hi_eff_num = hi_eff_den = 0
    for s in detected:
        sess_tools.extend(s.session_tool_counts_30d)
        orch_flags.extend(s.session_orch_flags_30d)
        ctx_sizes.extend(s.context_sizes_30d)
        think_num += s.thinking_turns_30d
        think_den += s.thinking_eligible_turns_30d
        hi_eff_num += s.high_effort_turns_30d
        hi_eff_den += s.effort_reported_turns_30d
        if s.default_effort:
            efforts[s.display_name] = s.default_effort

    values = {
        "steps_per_prompt": (tool_calls / prompts) if prompts else 0.0,
        "long_session_share": (sum(1 for x in sess_tools if x >= 30) / len(sess_tools)) if sess_tools else 0.0,
        "thinking_share": (think_num / think_den) if think_den else 0.0,
        "orchestration_share": (sum(1 for x in orch_flags if x) / len(orch_flags)) if orch_flags else 0.0,
        "median_context": median(ctx_sizes),
    }
    signals = []
    for key, label, ref, unit in COMPLEXITY_SIGNALS:
        v = values[key]
        signals.append({
            "key": key,
            "label": label,
            "value": round(v, 3) if unit == "%" else round(v, 1),
            "reference": ref,
            "unit": unit,
            "score": round(min(1.0, v / ref) if ref else 0.0, 3),
        })
    has_data = prompts > 0 and (tool_calls > 0 or think_den > 0)
    score = int(round(100 * sum(x["score"] for x in signals) / len(signals))) if has_data else 0
    level = "Not enough data" if not has_data else next(name for floor, name in COMPLEXITY_LEVELS if score >= floor)
    return {
        "score": score,
        "level": level,
        "signals": signals,
        "p50_steps_per_session": round(median(sess_tools), 1),
        "p90_steps_per_session": round(percentile([float(x) for x in sess_tools], 0.9), 1) if sess_tools else 0.0,
        "default_effort": efforts,
        "high_effort_turn_share": round(hi_eff_num / hi_eff_den, 3) if hi_eff_den else None,
    }


HEAVY_RULES = {"active_days": 15, "prompts": 200, "cost_usd": 200}
REGULAR_RULES = {"active_days": 6, "prompts": 50}


def compute_reference_tier(summary: Dict[str, Any]) -> Dict[str, Any]:
    days = summary["active_days_30d"]
    prompts = summary["total_user_messages_30d"]
    cost = summary["total_gtv_30d_usd"]
    checks = [
        {"label": "Active days", "value": days, "needed": HEAVY_RULES["active_days"], "unit": "days",
         "passed": days >= HEAVY_RULES["active_days"]},
        {"label": "Prompts", "value": prompts, "needed": HEAVY_RULES["prompts"], "unit": "prompts",
         "passed": prompts >= HEAVY_RULES["prompts"]},
        {"label": "API-equivalent cost", "value": round(cost), "needed": HEAVY_RULES["cost_usd"], "unit": "usd",
         "passed": cost >= HEAVY_RULES["cost_usd"]},
    ]
    if all(c["passed"] for c in checks):
        tier = "Heavy user"
    elif days >= REGULAR_RULES["active_days"] and prompts >= REGULAR_RULES["prompts"]:
        tier = "Regular user"
    elif days >= 1:
        tier = "Light user"
    else:
        tier = "No recent activity"
    return {"reference_tier": tier, "heavy_checks": checks, "rules": {"heavy": HEAVY_RULES, "regular": REGULAR_RULES}}


def fmt_tokens(n: float) -> str:
    n = float(n or 0)
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.0f}K"
    return f"{n:.0f}"


def fmt_usd(x: float) -> str:
    x = float(x or 0)
    if x >= 10:
        return f"${x:,.0f}"
    if x >= 0.01:
        return f"${x:,.2f}"
    return "<$0.01" if x > 0 else "$0"


def fmt_pct(x: float) -> str:
    x = float(x or 0) * 100
    if 0 < x < 1:
        return "<1%"
    return f"{x:.0f}%"


def generate_report(recipient: str = DEFAULT_RECIPIENT, other_agents: Optional[List[str]] = None) -> Dict[str, Any]:
    home = Path.home()
    now = dt.datetime.now(LOCAL_TZ)
    cutoff_30 = dt.datetime.combine(now.date() - dt.timedelta(days=29), dt.time.min, tzinfo=LOCAL_TZ)
    cutoff_90 = dt.datetime.combine(now.date() - dt.timedelta(days=89), dt.time.min, tzinfo=LOCAL_TZ)

    scanners = [
        scan_claude_code(home, now, cutoff_30, cutoff_90),
        scan_codex(home, now, cutoff_30, cutoff_90),
        scan_hermes(home, now, cutoff_30, cutoff_90),
        scan_pi(home, now, cutoff_30, cutoff_90),
        scan_openclaw(home, now, cutoff_30, cutoff_90),
        scan_cursor(home, now, cutoff_30, cutoff_90),
        scan_gemini_cli(home, now, cutoff_30, cutoff_90),
        scan_antigravity(home, now, cutoff_30, cutoff_90),
        scan_opencode(home, now, cutoff_30, cutoff_90),
        scan_kimi_code(home, now, cutoff_30, cutoff_90),
        scan_glm_and_compat(home, now, cutoff_30, cutoff_90),
    ]
    scanners.extend(scan_other_agents(home, now, cutoff_30, cutoff_90))
    detected = [s for s in scanners if s.detected]

    days_30: Set[str] = set()
    days_90: Set[str] = set()
    daily_prompts_30: Counter[str] = Counter()
    daily_prompts_90: Counter[str] = Counter()
    daily_tokens_30: Counter[str] = Counter()
    daily_cost_30: defaultdict[str, float] = defaultdict(float)
    tool_cats: Counter[str] = Counter()
    model_turns: Counter[str] = Counter()
    model_tokens: Counter[str] = Counter()
    model_cost: defaultdict[str, float] = defaultdict(float)
    prompts_by_mode: Counter[str] = Counter()
    sessions_by_mode: Counter[str] = Counter()
    tok = Counter()
    totals = Counter()
    gtv_30 = gtv_90 = 0.0
    shared_skills = safe_count_entries(home / ".agents" / "skills")
    skills = shared_skills
    mcp = hooks = plugins = 0
    active_agents = 0

    for s in detected:
        days_30.update(s.active_days_30d)
        days_90.update(s.active_days_90d)
        daily_prompts_30.update(s.daily_user_msgs_30d)
        daily_prompts_90.update(s.daily_user_msgs_90d or s.daily_user_msgs_30d)
        daily_tokens_30.update(s.daily_tokens_30d)
        for d, g in s.daily_gtv_30d.items():
            daily_cost_30[d] += g
        tool_cats.update(s.tool_categories_30d)
        model_turns.update(s.model_turns_30d)
        model_tokens.update(s.model_tokens_30d)
        for m, g in s.model_gtv_30d.items():
            model_cost[m] += g
        prompts_by_mode.update(s.prompts_by_mode_30d)
        sessions_by_mode.update(s.sessions_by_mode_30d)
        for k in ("input", "output", "cache_read", "cache_write"):
            tok[k] += s.tokens_30d[k]
        totals["sessions_30d"] += s.sessions_30d
        totals["sessions_90d"] += s.sessions_90d
        totals["prompts_30d"] += s.user_msgs_30d
        totals["prompts_90d"] += s.user_msgs_90d
        totals["turns_30d"] += s.turns_30d
        totals["tools_30d"] += s.tool_calls_30d
        totals["tokens_90d"] += sum(v for k, v in s.tokens_90d.items() if k != "reasoning")
        gtv_30 += s.gtv_30d_usd
        gtv_90 += s.gtv_90d_usd
        skills += s.skills_count
        mcp += s.mcp_servers_count
        hooks += s.hooks_count
        plugins += s.plugins_or_agents_count
        if s.active_days_30d:
            active_agents += 1

    def series(n_days: int, fn) -> List[Dict[str, Any]]:
        out = []
        for offset in range(n_days - 1, -1, -1):
            d = (now.date() - dt.timedelta(days=offset)).isoformat()
            out.append(fn(d))
        return out

    daily_30 = series(30, lambda d: {
        "date": d,
        "active": d in days_30,
        "prompts": int(daily_prompts_30.get(d, 0)),
        "tokens": int(daily_tokens_30.get(d, 0)),
        "cost_usd": round(daily_cost_30.get(d, 0.0), 2),
    })
    daily_90 = series(90, lambda d: {"date": d, "active": d in days_90, "prompts": int(daily_prompts_90.get(d, 0))})

    total_turns = sum(model_turns.values())
    models = []
    for m in sorted(set(model_turns) | set(model_tokens), key=lambda k: (model_turns.get(k, 0), model_cost.get(k, 0.0)), reverse=True):
        _, listed = price_for(m)
        models.append({
            "model": m,
            "provider": classify_provider(m),
            "tier": classify_model_tier(m),
            "calls": int(model_turns.get(m, 0)),
            "call_share": round(model_turns.get(m, 0) / total_turns, 4) if total_turns else 0.0,
            "tokens": int(model_tokens.get(m, 0)),
            "cost_usd": round(model_cost.get(m, 0.0), 2),
            "list_price": listed,
        })
    tier_share: Counter[str] = Counter()
    for row in models:
        tier_share[row["tier"]] += row["calls"]

    input_side = tok["input"] + tok["cache_read"] + tok["cache_write"]
    summary = {
        "active_days_30d": len(days_30),
        "active_days_90d": len(days_90),
        "longest_streak_30d": compute_longest_streak(days_30),
        "daily_30d": daily_30,
        "daily_90d": daily_90,
        "detected_agents": len(detected),
        "active_agents_30d": active_agents,
        "total_sessions_30d": totals["sessions_30d"],
        "total_sessions_90d": totals["sessions_90d"],
        "total_user_messages_30d": totals["prompts_30d"],
        "total_user_messages_90d": totals["prompts_90d"],
        "prompts_by_mode_30d": dict(prompts_by_mode),
        "sessions_by_mode_30d": dict(sessions_by_mode),
        "total_model_calls_30d": totals["turns_30d"],
        "total_tool_calls_30d": totals["tools_30d"],
        "tokens_30d": {
            "total": sum(tok.values()),
            "input": tok["input"],
            "output": tok["output"],
            "cache_read": tok["cache_read"],
            "cache_write": tok["cache_write"],
            "cache_read_share_of_input": round(tok["cache_read"] / input_side, 3) if input_side else None,
        },
        "total_tokens_90d": totals["tokens_90d"],
        "total_gtv_30d_usd": round(gtv_30, 2),
        "total_gtv_90d_usd": round(gtv_90, 2),
        "setup": {"skills": skills, "shared_skills": shared_skills, "mcp_servers": mcp, "hooks": hooks, "plugins_or_agents": plugins},
        "tool_categories_30d": dict(tool_cats.most_common()),
        "models_30d": models,
        "model_tier_share_30d": {k: round(v / total_turns, 4) for k, v in tier_share.items()} if total_turns else {},
    }

    clean_others = [
        re.sub(r"[^a-zA-Z0-9._\s+一-鿿-]", "", x).strip()[:40]
        for x in (other_agents or [])
        if x and x.strip()
    ]
    payload = {
        "schema_version": VERSION,
        "generated_at": now.isoformat(timespec="minutes"),
        "os_family": {"Darwin": "macOS"}.get(platform.system(), platform.system()),
        "privacy": {
            "network_requests": 0,
            "included": ["counts", "dates", "model names", "tool categories"],
            "never_included": [
                "prompts or responses", "code", "file paths", "project or repository names",
                "skill, MCP or plugin names", "usernames, hostnames or emails",
            ],
        },
        "summary": summary,
        "task_complexity": compute_task_complexity(detected, summary),
        "tier": compute_reference_tier(summary),
        "agents": [s.to_dict() for s in detected],
        "other_self_reported_agents": clean_others,
    }
    payload["submission"] = build_submission_links(recipient, payload)
    return payload


def build_submission_links(recipient: str, report: Dict[str, Any]) -> Dict[str, str]:
    s = report["summary"]
    tier = report["tier"]["reference_tier"]
    subject = f"Coding agent usage report · {tier} · active {s['active_days_30d']}/30 days"
    body = (
        "Hi Kylon team,\n\n"
        "Attached is my coding agent usage report (coding-agent-report.html), generated on my own "
        "computer with the open-source script. I reviewed it before sending.\n\n"
        "Name: \nRole I'm applying for: \n\n"
        f"Summary (last 30 days): {tier} · active {s['active_days_30d']}/30 days · "
        f"{s['total_user_messages_30d']:,} prompts · {fmt_usd(s['total_gtv_30d_usd'])} API-equivalent · "
        f"task complexity {report['task_complexity']['score']}/100\n"
    )
    q = urllib.parse.quote
    return {
        "recipient": recipient,
        "subject": subject,
        "gmail_compose_url": f"https://mail.google.com/mail/?view=cm&fs=1&to={q(recipient)}&su={q(subject)}&body={q(body)}",
        "outlook_compose_url": f"https://outlook.live.com/mail/0/deeplink/compose?to={q(recipient)}&subject={q(subject)}&body={q(body)}",
        "outlook_work_compose_url": f"https://outlook.office.com/mail/deeplink/compose?to={q(recipient)}&subject={q(subject)}&body={q(body)}",
    }


# ---------------------------------------------------------------------------
# HTML report (self-contained: no external fonts, scripts or images)
# ---------------------------------------------------------------------------

KYLON_ICON = (
    '<svg class="logo" viewBox="0 0 240 240" aria-hidden="true">'
    '<rect width="240" height="240" rx="48" fill="#045C45"/>'
    '<path d="M112 56L184 112L128 184L56 128Z" fill="#003B00"/>'
    '<path d="M112 56l6.5 52.1a12 12 0 0 0-10.5 10.8A84 84 0 0 1 56.5 64C56 59.6 59.6 56 64 56z" fill="#FFCCE6"/>'
    '<path d="M108.1 121.5a12 12 0 0 0 10.8 10.4A84 84 0 0 1 64 183.5c-4.4.5-8-3.1-8-7.5V128z" fill="#F4FF7F"/>'
    '<path d="M131.9 121.1A84 84 0 0 1 183.5 176c.5 4.4-3.1 8-7.5 8H128l-6.5-52.1a12 12 0 0 0 10.4-10.8z" fill="#F4FF7F"/>'
    '<path d="M176 56.5c4.4-.5 8 3.1 8 7.5v48l-52.1 6.5a12 12 0 0 0-10.4-10.4A84 84 0 0 1 176 56.5z" fill="#FFCCE6"/>'
    "</svg>"
)

CSS = """
:root{--bg:#fff;--card:#fafbf8;--fg:#090e00;--muted:#5b5f55;--faint:#8a8f82;--line:#0000001a;--soft:#d1d9bc40;
--accent:#045c45;--accent-2:#12a594;--accent-3:#a4d928;--good:#0b7a5c;--good-bg:#ddfdc6;--warn:#b54708;--warn-bg:#fff1e0;
--l0:#d1d9bc4d;--l1:#c9e6b7;--l2:#8cc79b;--l3:#3f9a7a;--l4:#045c45;--tier-frontier:#045c45;--tier-standard:#6fb59a;--tier-light:#d6e3b5}
@media (prefers-color-scheme:dark){:root{--bg:#1d1f1b;--card:#262924;--fg:#eeeeee;--muted:#b4b4b4;--faint:#8d918a;--line:#ffffff1f;--soft:#f2f3f114;
--accent:#5fcf9f;--accent-2:#5dcec4;--accent-3:#b8e636;--good:#7fe0b4;--good-bg:#173d2f;--warn:#ffb27d;--warn-bg:#3b2618;
--l0:#ffffff12;--l1:#1f4a3a;--l2:#2c7358;--l3:#45a47d;--l4:#7fe0b4;--tier-frontier:#5fcf9f;--tier-standard:#2f7d62;--tier-light:#55613d}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 "Geist",ui-sans-serif,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;-webkit-font-smoothing:antialiased}
.page{max-width:880px;margin:0 auto;padding:40px 24px 56px}
.num{font-variant-numeric:tabular-nums}
header.top{display:flex;align-items:center;gap:12px;margin-bottom:28px}
.logo{width:28px;height:28px;flex:none}
header.top .title{font-weight:600;font-size:15px}
header.top .meta{margin-left:auto;color:var(--muted);font-size:13px;text-align:right}
.hero{padding:28px;border:1px solid var(--line);border-radius:16px;background:var(--card)}
.verdict{display:inline-flex;align-items:center;gap:8px;font-weight:600;font-size:13px;padding:4px 12px;border-radius:999px;background:var(--good-bg);color:var(--good)}
.verdict.warn{background:var(--warn-bg);color:var(--warn)}
.verdict i{width:8px;height:8px;border-radius:50%;background:currentColor;display:inline-block}
h1{font-size:28px;line-height:1.25;letter-spacing:-.01em;margin:14px 0 6px;font-weight:600}
.lede{color:var(--muted);margin:0 0 20px;max-width:640px}
.checks{display:flex;flex-wrap:wrap;gap:8px 20px;font-size:13.5px;color:var(--muted)}
.checks span b{color:var(--fg);font-weight:600}
.checks .ok::before{content:"\\2713";color:var(--good);font-weight:700;margin-right:6px}
.checks .no::before{content:"\\2715";color:var(--warn);font-weight:700;margin-right:6px}
.tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:1px;background:var(--line);border:1px solid var(--line);border-radius:14px;overflow:hidden;margin:20px 0 40px}
.tile{background:var(--bg);padding:16px 18px}
.tile .k{color:var(--muted);font-size:12.5px}
.tile .v{font-size:26px;font-weight:600;letter-spacing:-.01em;margin:2px 0}
.tile .s{color:var(--faint);font-size:12.5px;line-height:1.4}
section{margin:0 0 44px}
h2{font-size:17px;font-weight:600;margin:0 0 4px}
.sub{color:var(--muted);font-size:13.5px;margin:0 0 16px}
.card{border:1px solid var(--line);border-radius:14px;padding:18px 20px;background:var(--bg)}
svg text{fill:var(--faint);font:11px ui-sans-serif,-apple-system,"Segoe UI",sans-serif}
.cal rect.c{rx:2px}
.l0{fill:var(--l0)}.l1{fill:var(--l1)}.l2{fill:var(--l2)}.l3{fill:var(--l3)}.l4{fill:var(--l4)}
.actv{display:flex;gap:32px;align-items:center}.calwrap{flex:1 1 auto;min-width:0}.facts{flex:none;width:210px;display:grid;gap:14px}
.facts .fv{font-size:20px;font-weight:600}.facts .fk{color:var(--muted);font-size:12.5px}
.sharecell{display:flex;align-items:center;justify-content:flex-end;gap:10px}.sharecell .mini{width:110px;margin:0}.sharecell .pct{width:34px;text-align:right}
.legend-scale{display:flex;align-items:center;gap:4px;font-size:12px;color:var(--faint);justify-content:flex-end;margin-top:8px}
.legend-scale i{width:11px;height:11px;border-radius:2px;display:inline-block}
.tabs>input{position:absolute;opacity:0;pointer-events:none}
.tabs>label{display:inline-block;font-size:13px;padding:5px 12px;border-radius:999px;color:var(--muted);cursor:pointer;border:1px solid transparent}
.tabs>label:hover{color:var(--fg)}
.tabs>.panel{display:none;margin-top:14px}
#t1:checked~label[for=t1],#t2:checked~label[for=t2],#t3:checked~label[for=t3]{background:var(--soft);color:var(--fg);border-color:var(--line)}
#t1:checked~.p1,#t2:checked~.p2,#t3:checked~.p3{display:block}
.bar{fill:var(--accent)}.bar:hover{opacity:.75}.grid{stroke:var(--line)}
.panel .foot{display:flex;justify-content:space-between;color:var(--faint);font-size:12.5px;margin-top:6px}
.score{display:flex;align-items:baseline;gap:10px;margin-bottom:6px}
.score .big{font-size:40px;font-weight:600;letter-spacing:-.02em}
.score .of{color:var(--faint);font-size:15px}
.score .lvl{font-weight:600;margin-left:6px}
.rows{margin-top:14px}
.row{display:grid;grid-template-columns:minmax(0,1.6fr) 90px minmax(0,1.2fr);gap:14px;align-items:center;padding:9px 0;border-top:1px solid var(--line);font-size:14px}
.row .val{text-align:right;font-weight:600}
.track{height:6px;border-radius:999px;background:var(--soft);overflow:hidden}
.fill{height:100%;border-radius:999px;background:var(--accent)}
.row .ref{color:var(--faint);font-size:12px;margin-top:4px}
.note{color:var(--muted);font-size:13px;margin-top:12px}
.stack{display:flex;height:10px;border-radius:999px;overflow:hidden;background:var(--soft);margin:4px 0 10px}
.stack span{display:block;height:100%}
.keys{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;color:var(--muted)}
.keys i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:6px;vertical-align:0}
.keys b{color:var(--fg);font-weight:600;margin-left:4px}
table{width:100%;border-collapse:collapse;font-size:14px}
th{font-weight:500;color:var(--faint);font-size:12.5px;text-align:left;padding:0 10px 8px 0}
td{padding:10px 10px 10px 0;border-top:1px solid var(--line);vertical-align:middle}
th.r,td.r{text-align:right}
td.r{font-variant-numeric:tabular-nums}
td .mini{display:block;height:4px;border-radius:999px;background:var(--soft);margin-top:6px;overflow:hidden}
td .mini span{display:block;height:100%;background:var(--accent)}
.tag{font-size:11.5px;padding:1px 8px;border-radius:999px;border:1px solid var(--line);color:var(--muted);white-space:nowrap}
.model{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13px}
.dim{color:var(--faint)}
.idle{color:var(--muted);font-size:13.5px;margin-top:14px}
.privacy{border:1px solid var(--line);border-radius:14px;padding:18px 20px;background:var(--card);font-size:13.5px;color:var(--muted)}
.privacy b{color:var(--fg);font-weight:600}
.privacy ul{margin:8px 0 0;padding-left:18px}
.privacy li{margin:3px 0}
details{margin-top:14px;font-size:13.5px;color:var(--muted)}
summary{cursor:pointer;color:var(--fg);font-weight:500}
details dl{margin:10px 0 0}
details dt{color:var(--fg);font-weight:500;margin-top:8px}
details dd{margin:2px 0 0}
footer{color:var(--faint);font-size:12.5px;margin-top:28px}
@media (max-width:680px){
.page{padding:24px 16px 40px}.hero{padding:20px}h1{font-size:23px}
.tiles{grid-template-columns:repeat(2,minmax(0,1fr))}.tile .v{font-size:22px}
header.top .meta{display:none}
.row{grid-template-columns:minmax(0,1fr) 72px}.row .barcell{grid-column:1/-1}
.hide-sm{display:none}.actv{flex-direction:column;align-items:stretch;gap:18px}.facts{width:auto;grid-template-columns:repeat(3,minmax(0,1fr))}.sharecell .mini{width:56px}
}
@media print{.tabs>.panel{display:block!important}.tabs>label{display:none}}
"""


def esc(x: Any) -> str:
    return html.escape(str(x), quote=True)


def svg_bars(values: List[float], dates: List[str], fmt, label: str) -> str:
    w, h, top, bottom = 720, 150, 14, 22
    n = max(1, len(values))
    peak = max(values) if values and max(values) > 0 else 1.0
    slot = w / n
    bw = max(2.0, slot * 0.68)
    plot_h = h - top - bottom
    parts = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="{esc(label)}">']
    for frac in (1.0, 0.5):
        y = top + plot_h * (1 - frac)
        parts.append(f'<line class="grid" x1="0" x2="{w}" y1="{y:.1f}" y2="{y:.1f}" stroke-dasharray="2 3"/>')
    parts.append(f'<text x="0" y="{top - 4}">{esc(fmt(peak))}</text>')
    for i, v in enumerate(values):
        bh = 0 if v <= 0 else max(1.5, plot_h * v / peak)
        x = i * slot + (slot - bw) / 2
        y = top + plot_h - bh
        parts.append(f'<rect class="bar" x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2">'
                     f'<title>{esc(dates[i])}: {esc(fmt(v))}</title></rect>')
    for i in sorted({0, n // 2, n - 1}):
        d = dt.date.fromisoformat(dates[i])
        anchor = "start" if i == 0 else "end" if i == n - 1 else "middle"
        x = 0 if i == 0 else w if i == n - 1 else i * slot + slot / 2
        parts.append(f'<text x="{x:.1f}" y="{h - 4}" text-anchor="{anchor}">{d.strftime("%b")} {d.day}</text>')
    parts.append("</svg>")
    return "".join(parts)


def svg_calendar(daily_90: List[Dict[str, Any]]) -> str:
    vals = [d["prompts"] for d in daily_90 if d["prompts"] > 0]
    qs = [percentile([float(v) for v in vals], p) for p in (0.25, 0.5, 0.75)] if vals else [1, 2, 3]

    def level(d: Dict[str, Any]) -> int:
        if not d["active"] and d["prompts"] == 0:
            return 0
        p = d["prompts"]
        if p <= qs[0]:
            return 1
        if p <= qs[1]:
            return 2
        if p <= qs[2]:
            return 3
        return 4

    first = dt.date.fromisoformat(daily_90[0]["date"])
    start = first - dt.timedelta(days=first.weekday())  # Monday of the first week
    cell, gap, left, top = 15, 4, 28, 18
    weeks = ((dt.date.fromisoformat(daily_90[-1]["date"]) - start).days // 7) + 1
    w = left + weeks * (cell + gap)
    h = top + 7 * (cell + gap)
    parts = [f'<svg class="cal" viewBox="0 0 {w} {h}" width="100%" style="max-width:{w * 1.3:.0f}px" role="img" aria-label="Daily activity, last 90 days">']
    for row, name in ((0, "Mon"), (2, "Wed"), (4, "Fri")):
        parts.append(f'<text x="0" y="{top + row * (cell + gap) + 10}">{name}</text>')
    last_month = None
    for d in daily_90:
        day = dt.date.fromisoformat(d["date"])
        wk = (day - start).days // 7
        x = left + wk * (cell + gap)
        y = top + day.weekday() * (cell + gap)
        if day.month != last_month and day.weekday() <= 3:
            parts.append(f'<text x="{x}" y="11">{day.strftime("%b")}</text>')
            last_month = day.month
        tip = f'{day.strftime("%a %b")} {day.day}: ' + (f'{d["prompts"]:,} prompts' if d["prompts"] else ("active" if d["active"] else "no activity"))
        parts.append(f'<rect class="c l{level(d)}" x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2"><title>{esc(tip)}</title></rect>')
    parts.append("</svg>")
    return "".join(parts)


DATA_QUALITY_LABEL = {
    "full_telemetry": "Full usage logs",
    "session_metadata": "Session list only",
    "config_only": "Settings only",
}


def render_html(report: Dict[str, Any]) -> str:
    s = report["summary"]
    tier = report["tier"]
    cx = report["task_complexity"]
    agents = report["agents"]
    gen = dt.datetime.fromisoformat(report["generated_at"])
    tz_name = gen.strftime("%Z") or gen.strftime("UTC%z")
    prompts = s["total_user_messages_30d"]
    pm = s["prompts_by_mode_30d"]
    tok = s["tokens_30d"]

    active = sorted([a for a in agents if a["active_days_30d"] > 0],
                    key=lambda a: (a.get("gtv_30d_usd") or 0, a["user_messages_30d"], a["sessions_30d"]), reverse=True)
    idle = [a["display_name"] for a in agents if a["active_days_30d"] == 0]
    top_agent = active[0]["display_name"] if active else None
    models = s["models_30d"]
    tier_share = s["model_tier_share_30d"]
    top_tier = max(tier_share, key=tier_share.get) if tier_share else None

    # ---- hero
    t = tier["reference_tier"]
    warn = "" if t == "Heavy user" else " warn"
    if s["active_days_30d"]:
        lede = (f"Active on {s['active_days_30d']} of the last 30 days, with {prompts:,} prompts "
                f"across {s['total_sessions_30d']:,} sessions")
        if top_agent:
            lede += f". Most work runs in {top_agent}"
            if top_tier and models:
                lede += f", mainly on {TIER_LABEL[top_tier].lower()} models ({esc(models[0]['model'])})"
        lede += "."
    else:
        lede = "No coding agent activity was found on this computer in the last 30 days."

    def check_text(c: Dict[str, Any]) -> str:
        v = fmt_usd(c["value"]) if c["unit"] == "usd" else f"{c['value']:,}"
        need = fmt_usd(c["needed"]) if c["unit"] == "usd" else f"{c['needed']:,}"
        unit = {"days": " of 30 days active", "prompts": " prompts", "usd": " API-equivalent"}[c["unit"]]
        return f'<span class="{"ok" if c["passed"] else "no"}"><b class="num">{esc(v)}</b>{unit} <span class="dim">(heavy: {esc(need)}+)</span></span>'

    checks = "".join(check_text(c) for c in tier["heavy_checks"])

    # ---- tiles
    auto = pm.get("automated", 0)
    inter = max(0, prompts - auto)
    mode_line = (f"{inter:,} typed · {auto:,} via scripts or SDK" if prompts and auto
                 else "all typed in a terminal, IDE or app" if prompts else "none found")
    cache_share = tok.get("cache_read_share_of_input")
    tiles = [
        ("Active days", f"{s['active_days_30d']}<span class='dim' style='font-size:15px'> / 30</span>",
         "every day this month" if s["active_days_30d"] >= 30 else f"longest streak {s['longest_streak_30d']} days"),
        ("Prompts", f"{prompts:,}", mode_line),
        ("Agent steps", f"{s['total_tool_calls_30d']:,}",
         f"tool calls across {s['total_sessions_30d']:,} sessions"),
        ("API-equivalent cost", esc(fmt_usd(s["total_gtv_30d_usd"])),
         f"{fmt_tokens(tok['total'])} tokens" + (f", {fmt_pct(cache_share)} cache reads" if cache_share else "")),
    ]
    tiles_html = "".join(
        f'<div class="tile"><div class="k">{k}</div><div class="v num">{v}</div><div class="s">{esc(sub)}</div></div>'
        for k, v, sub in tiles)

    # ---- activity facts (90 days)
    d90 = s["daily_90d"]
    act90 = {d["date"] for d in d90 if d["active"] or d["prompts"]}
    weekend = [d for d in d90 if dt.date.fromisoformat(d["date"]).weekday() >= 5]
    wk_active = sum(1 for d in weekend if d["date"] in act90)
    by_wd = Counter()
    for d in d90:
        by_wd[dt.date.fromisoformat(d["date"]).strftime("%A")] += d["prompts"]
    busiest = by_wd.most_common(1)[0][0] if by_wd and by_wd.most_common(1)[0][1] > 0 else "—"
    facts = [
        (f"{len(act90)} / {len(d90)}", "days active"),
        (f"{compute_longest_streak(act90)} days", "longest streak"),
        (f"{wk_active} / {len(weekend)}", "weekend days active"),
    ]
    facts_html = "".join(f'<div><div class="fv num">{esc(v)}</div><div class="fk">{esc(k)}</div></div>' for v, k in facts)

    # ---- trends
    d30 = s["daily_30d"]
    dates = [d["date"] for d in d30]
    avg = lambda key: sum(d[key] for d in d30) / 30.0
    trend_html = (
        '<div class="tabs">'
        '<input type="radio" name="trend" id="t1" checked><label for="t1">Prompts</label>'
        '<input type="radio" name="trend" id="t2"><label for="t2">API-equivalent cost</label>'
        '<input type="radio" name="trend" id="t3"><label for="t3">Tokens</label>'
        f'<div class="panel p1">{svg_bars([d["prompts"] for d in d30], dates, lambda v: f"{v:,.0f} prompts", "Prompts per day")}'
        f'<div class="foot"><span>Per day, last 30 days</span><span class="num">avg {avg("prompts"):,.0f} / day</span></div></div>'
        f'<div class="panel p2">{svg_bars([d["cost_usd"] for d in d30], dates, fmt_usd, "API-equivalent cost per day")}'
        f'<div class="foot"><span>Per day, at public API list prices</span><span class="num">avg {esc(fmt_usd(avg("cost_usd")))} / day</span></div></div>'
        f'<div class="panel p3">{svg_bars([d["tokens"] for d in d30], dates, fmt_tokens, "Tokens per day")}'
        f'<div class="foot"><span>Per day, including cache reads</span><span class="num">avg {fmt_tokens(avg("tokens"))} / day</span></div></div>'
        "</div>"
    )

    # ---- complexity
    def sig_val(x: Dict[str, Any]) -> str:
        if x["unit"] == "%":
            return fmt_pct(x["value"])
        if x["unit"] == "tokens":
            return fmt_tokens(x["value"])
        return f"{x['value']:.1f}"

    def sig_ref(x: Dict[str, Any]) -> str:
        r = x["reference"]
        r_txt = fmt_pct(r) if x["unit"] == "%" else fmt_tokens(r) if x["unit"] == "tokens" else f"{r:.0f}"
        return f"full marks at {r_txt}"

    rows = "".join(
        f'<div class="row"><div>{esc(x["label"])}<div class="ref">{esc(sig_ref(x))}</div></div>'
        f'<div class="val num">{esc(sig_val(x))}</div>'
        f'<div class="barcell"><div class="track"><div class="fill" style="width:{x["score"] * 100:.0f}%"></div></div></div></div>'
        for x in cx["signals"])
    eff_bits = [f"{esc(k)} {esc(v)}" for k, v in cx["default_effort"].items()]
    notes = []
    if eff_bits:
        notes.append("Default reasoning effort: " + ", ".join(eff_bits) + ".")
    if cx.get("high_effort_turn_share") is not None:
        notes.append(f"{fmt_pct(cx['high_effort_turn_share'])} of Codex / Pi turns ran at high effort or above.")
    if cx["p90_steps_per_session"]:
        notes.append(f"A typical session runs {cx['p50_steps_per_session']:.0f} agent steps; the longest tenth run {cx['p90_steps_per_session']:.0f}+.")
    cats = s["tool_categories_30d"]
    cat_total = sum(cats.values()) or 1
    palette = ["var(--accent)", "var(--accent-2)", "var(--accent-3)", "#6550b9", "#cc4e00", "#c2298a", "var(--faint)", "var(--line)"]
    cat_items = list(cats.items())[:8]
    stack_cats = "".join(f'<span style="width:{v / cat_total * 100:.2f}%;background:{palette[i]}" title="{esc(TOOL_CATEGORY_LABEL.get(k, k))}"></span>' for i, (k, v) in enumerate(cat_items))
    keys_cats = "".join(f'<span><i style="background:{palette[i]}"></i>{esc(TOOL_CATEGORY_LABEL.get(k, k))}<b class="num">{fmt_pct(v / cat_total)}</b></span>' for i, (k, v) in enumerate(cat_items))
    complexity_html = (
        f'<div class="score"><span class="big num">{cx["score"]}</span><span class="of">/ 100</span><span class="lvl">{esc(cx["level"])}</span></div>'
        f'<div class="rows">{rows}</div>'
        + (f'<p class="note">{" ".join(notes)}</p>' if notes else "")
        + (f'<div style="margin-top:22px"><div class="k" style="font-size:13.5px;margin-bottom:2px">What the agent steps were</div>'
           f'<div class="stack">{stack_cats}</div><div class="keys">{keys_cats}</div></div>' if cats else "")
    )

    # ---- models
    tier_order = ["frontier", "standard", "light"]
    tier_stack = "".join(f'<span style="width:{tier_share.get(k, 0) * 100:.2f}%;background:var(--tier-{k})"></span>' for k in tier_order if tier_share.get(k))
    tier_keys = "".join(f'<span><i style="background:var(--tier-{k})"></i>{TIER_LABEL[k]}<b class="num">{fmt_pct(tier_share.get(k, 0))}</b></span>' for k in tier_order if tier_share.get(k))
    shown = [m for m in models if m["call_share"] >= 0.005][:8]
    rest = [m for m in models if m not in shown]
    model_rows = ""
    estimated = False
    for m in shown:
        star = "" if m["list_price"] else "*"
        estimated = estimated or not m["list_price"]
        model_rows += (
            f'<tr><td><span class="model">{esc(m["model"])}</span></td>'
            f'<td class="hide-sm"><span class="tag">{TIER_LABEL[m["tier"]]}</span></td>'
            f'<td class="r"><div class="sharecell"><span class="mini"><span style="width:{m["call_share"] * 100:.1f}%"></span></span><span class="pct">{fmt_pct(m["call_share"])}</span></div></td>'
            f'<td class="r hide-sm">{m["calls"]:,}</td>'
            f'<td class="r">{esc(fmt_usd(m["cost_usd"]))}{star}</td></tr>')
    if rest:
        rc = sum(m["calls"] for m in rest)
        rcost = sum(m["cost_usd"] for m in rest)
        estimated = estimated or any(not m["list_price"] for m in rest)
        model_rows += (f'<tr><td class="dim">{len(rest)} other model{"s" if len(rest) > 1 else ""}</td><td class="hide-sm"></td>'
                       f'<td class="r dim"><div class="sharecell"><span class="pct">{fmt_pct(rc / max(1, s["total_model_calls_30d"]))}</span></div></td><td class="r hide-sm dim">{rc:,}</td>'
                       f'<td class="r dim">{esc(fmt_usd(rcost))}</td></tr>')
    models_html = (
        (f'<div class="stack">{tier_stack}</div><div class="keys" style="margin-bottom:18px">{tier_keys}</div>' if tier_stack else "")
        + '<table><thead><tr><th>Model</th><th class="hide-sm">Tier</th><th class="r">Share of calls</th>'
          '<th class="r hide-sm">Calls</th><th class="r">API-equivalent</th></tr></thead>'
        + f"<tbody>{model_rows}</tbody></table>"
        + ('<p class="note">* No public list price built into the script; estimated at its tier\'s rate.</p>' if estimated else "")
    ) if models else '<p class="note">No model usage found in local logs.</p>'

    # ---- agents
    agent_rows = ""
    for a in active:
        partial = a["data_quality"] != "full_telemetry"
        prompts_a = "—" if partial and not a["user_messages_30d"] else f'{a["user_messages_30d"]:,}'
        cost_a = esc(fmt_usd(a["gtv_30d_usd"])) if a.get("gtv_30d_usd") else "—"
        steps_a = "—" if partial and not a["tool_calls_30d"] else "{:,}".format(a["tool_calls_30d"])
        agent_rows += (
            f'<tr><td><b style="font-weight:600">{esc(a["display_name"])}</b>'
            + (f'<div class="dim" style="font-size:12px">{DATA_QUALITY_LABEL.get(a["data_quality"], "")}</div>' if partial else "")
            + f'</td><td class="r">{a["active_days_30d"]}</td><td class="r">{a["sessions_30d"]:,}</td>'
            f'<td class="r">{prompts_a}</td><td class="r hide-sm">{steps_a}</td><td class="r">{cost_a}</td></tr>')
    others = report.get("other_self_reported_agents") or []
    agents_html = (
        ('<table><thead><tr><th>Agent</th><th class="r">Active days</th><th class="r">Sessions</th><th class="r">Prompts</th>'
         '<th class="r hide-sm">Agent steps</th><th class="r">API-equivalent</th></tr></thead>'
         f"<tbody>{agent_rows}</tbody></table>") if active else '<p class="note">No agent was used in the last 30 days.</p>'
    )
    if idle:
        agents_html += f'<p class="idle">Installed, not used in the last 30 days: {esc(", ".join(idle))}.</p>'
    if others:
        agents_html += f'<p class="idle">Also uses, self-reported and not scanned: {esc(", ".join(others))}.</p>'
    setup = s["setup"]
    agents_html += (f'<p class="idle">Setup across agents: <b class="num" style="color:var(--fg)">{setup["skills"]}</b> skills, '
                    f'<b class="num" style="color:var(--fg)">{setup["mcp_servers"]}</b> MCP servers, '
                    f'<b class="num" style="color:var(--fg)">{setup["hooks"]}</b> hooks, '
                    f'<b class="num" style="color:var(--fg)">{setup["plugins_or_agents"]}</b> plugins or custom agents installed (counts only).</p>')

    rules = tier["rules"]
    definitions = (
        "<details><summary>How these numbers are counted</summary><dl>"
        "<dt>Prompt</dt><dd>A message sent to an agent by a person or a script. Tool results, sub-agent briefs, "
        "slash-command output, system reminders and conversation summaries are not counted. A resumed session is counted once.</dd>"
        "<dt>Agent step</dt><dd>One tool call the agent made (run a command, read or edit a file, search, call a sub-agent or MCP tool).</dd>"
        "<dt>API-equivalent cost</dt><dd>What the same tokens would cost at public API list prices, per model, including "
        "cache reads and writes. It shows volume; subscription plans pay much less.</dd>"
        f"<dt>Heavy user</dt><dd>Active on {rules['heavy']['active_days']}+ of the last 30 days, {rules['heavy']['prompts']:,}+ prompts "
        f"and {fmt_usd(rules['heavy']['cost_usd'])}+ API-equivalent. Regular: {rules['regular']['active_days']}+ days and "
        f"{rules['regular']['prompts']}+ prompts.</dd>"
        "<dt>Task complexity</dt><dd>Average of the five signals above, each scored against its reference point "
        "(the reference counts as full marks).</dd>"
        "<dt>Days</dt><dd>Counted in this computer's time zone.</dd>"
        "</dl></details>"
    )

    data_json = json.dumps({k: v for k, v in report.items() if k != "submission"}, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    title = f"Coding Agent Usage Report · {t}"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{esc(title)}</title>
<style>{CSS}</style>
</head>
<body>
<div class="page">
<header class="top">{KYLON_ICON}<span class="title">Coding Agent Usage Report</span>
<span class="meta num">Last 30 days · generated {gen.strftime('%b')} {gen.day}, {gen.year}, {gen.strftime('%H:%M')} {esc(tz_name)}</span></header>

<div class="hero">
<span class="verdict{warn}"><i></i>{esc(t)}</span>
<h1>{esc(lede)}</h1>
<div class="checks">{checks}</div>
</div>

<div class="tiles">{tiles_html}</div>

<section>
<h2>Activity</h2>
<p class="sub">Each square is a day; stronger color means more prompts. Last 90 days.</p>
<div class="card actv"><div class="calwrap">{svg_calendar(s["daily_90d"])}
<div class="legend-scale" style="justify-content:flex-start">Less <i style="background:var(--l0)"></i><i style="background:var(--l1)"></i><i style="background:var(--l2)"></i><i style="background:var(--l3)"></i><i style="background:var(--l4)"></i> More</div></div>
<div class="facts">{facts_html}</div></div>
</section>

<section>
<h2>Daily volume</h2>
<p class="sub">Last 30 days. Hover a bar for the day's number.</p>
<div class="card">{trend_html}</div>
</section>

<section>
<h2>Task complexity</h2>
<p class="sub">How much the agent does on its own per request, how long it runs, and how hard it reasons.</p>
<div class="card">{complexity_html}</div>
</section>

<section>
<h2>Models</h2>
<p class="sub">Which models answered, by share of model calls in the last 30 days.</p>
<div class="card">{models_html}</div>
</section>

<section>
<h2>Agents</h2>
<p class="sub">Coding agents found on this computer, last 30 days.</p>
<div class="card">{agents_html}</div>
</section>

<div class="privacy">
<b>What this report contains.</b> Counts, dates, model names and tool categories, read from local agent logs on
{esc(report["os_family"])} by the open-source script coding-agent-usage-report v{esc(report["schema_version"])}. It made no network requests.
<ul><li>Never included: prompts or responses, code, file paths, project or repository names, skill / MCP / plugin names, usernames, hostnames or emails.</li>
<li>The candidate reviewed this file before sending it.</li></ul>
{definitions}
</div>
<footer>The same numbers are embedded in this file as JSON (id "report-data") for automated intake.</footer>
</div>
<script type="application/json" id="report-data">{data_json}</script>
</body>
</html>
"""


def print_summary(report: Dict[str, Any], html_path: Path, json_path: Path) -> None:
    s = report["summary"]
    cx = report["task_complexity"]
    sub = report["submission"]
    print(f"{report['tier']['reference_tier']} · active {s['active_days_30d']}/30 days · "
          f"{s['total_user_messages_30d']:,} prompts · {s['total_tool_calls_30d']:,} agent steps · "
          f"{fmt_usd(s['total_gtv_30d_usd'])} API-equivalent · task complexity {cx['score']}/100 ({cx['level']})")
    print(f"\nReport: {html_path}\nData:   {json_path}")
    print("\nOpen the report, check it, then send it from Gmail or Outlook with the HTML file attached:")
    print(f"  Gmail:            {sub['gmail_compose_url']}")
    print(f"  Outlook.com:      {sub['outlook_compose_url']}")
    print(f"  Outlook (work):   {sub['outlook_work_compose_url']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Privacy-first local coding agent usage report")
    parser.add_argument("--recipient", default=DEFAULT_RECIPIENT, help="Hiring inbox the report is meant for")
    parser.add_argument("--out-dir", default=".", help="Where to write coding-agent-report.html and .json")
    parser.add_argument("--other-agents", default="", help="Comma-separated agents you use that are not scanned")
    parser.add_argument("--json-only", action="store_true", help="Print the JSON to stdout and write nothing")
    args = parser.parse_args()

    others = [x.strip() for x in args.other_agents.split(",") if x.strip()]
    report = generate_report(recipient=args.recipient, other_agents=others)
    if args.json_only:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "coding-agent-report.html"
    json_path = out_dir / "coding-agent-report.json"
    html_path.write_text(render_html(report), encoding="utf-8")
    json_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print_summary(report, html_path, json_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

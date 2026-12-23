"""Build mock agent logs without reading any real home directory."""
import json
import os
import sqlite3
from datetime import timedelta

AGENTS = {
    "claude_code", "codex", "hermes", "pi", "openclaw", "cursor", "gemini_cli",
    "antigravity", "opencode", "kimi_code", "glm_openclaude", "windsurf",
    "amp", "cline", "roo_code",
}
CONFIG_ONLY = {"glm_openclaude", "windsurf"}
PRIVATE_MARKER = "synthetic-private-item@example.invalid"
AGENT_PATH_OVERRIDE_ENV = (
    "CODEX_HOME",
    "COPILOT_HOME",
    "OPENCODE_DATA_DIR",
    "XDG_DATA_HOME",
    "CLAUDE_CONFIG_DIR",
    "APPDATA",
)


def isolate_agent_path_overrides(monkeypatch):
    for name in AGENT_PATH_OVERRIDE_ENV:
        monkeypatch.delenv(name, raising=False)


def build_fixture(home, now):
    timestamp = now.isoformat()

    def write(relative, contents):
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents, encoding="utf-8")
        os.utime(path, (now.timestamp(), now.timestamp()))
        return path

    def jsonl(relative, *events):
        write(relative, "\n".join(map(json.dumps, events)) + "\n")

    def database(relative, ddl, inserts):
        path = home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path)
        try:
            with conn:
                conn.executescript(ddl)
                for sql, values in inserts:
                    conn.execute(sql, values)
        finally:
            conn.close()

    jsonl(".claude/projects/demo/one.jsonl", {
        "type": "user", "timestamp": timestamp,
        "message": {"role": "user", "content": PRIVATE_MARKER},
    })
    jsonl(".codex/sessions/one.jsonl",
          {"type": "event_msg", "timestamp": timestamp,
           "payload": {"type": "user_message", "message": PRIVATE_MARKER}},
          {"type": "response_item", "timestamp": timestamp,
           "payload": {"type": "function_call", "name": "exec_command", "arguments": "{}"}})
    database(".hermes/state.db", "CREATE TABLE sessions(id TEXT, started_at TEXT, input_tokens INTEGER);", [
        ("INSERT INTO sessions VALUES(?, ?, ?)", ("demo", timestamp, 50)),
    ])
    jsonl(".pi/agent/sessions/one.jsonl", {
        "type": "message", "timestamp": timestamp,
        "message": {"role": "user", "content": PRIVATE_MARKER},
    })
    write(".openclaw/sessions/one.jsonl", "{}\n")
    database(".cursor/ai-tracking/ai-code-tracking.db",
             "CREATE TABLE ai_code_hashes(timestamp TEXT, model TEXT);"
             "CREATE TABLE conversation_summaries(updatedAt TEXT, model TEXT);", [
                 ("INSERT INTO conversation_summaries VALUES(?, ?)", (timestamp, "gpt-5")),
             ])
    write(".gemini/tmp/demo/chats/one.json", json.dumps({
        "messages": [{"timestamp": timestamp, "type": "user", "content": PRIVATE_MARKER}],
    }))
    database(".gemini/antigravity/conversation_summaries.db",
             "CREATE TABLE conversation_summaries(last_modified_time TEXT, step_count INTEGER, project_id TEXT);", [
                 ("INSERT INTO conversation_summaries VALUES(?, ?, ?)", (timestamp, 4, PRIVATE_MARKER)),
                 ("INSERT INTO conversation_summaries VALUES(?, ?, ?)",
                  ((now - timedelta(days=45)).isoformat(), 2, PRIVATE_MARKER)),
                 ("INSERT INTO conversation_summaries VALUES(?, ?, ?)",
                  ((now - timedelta(days=91)).isoformat(), 1, PRIVATE_MARKER)),
             ])
    database(".local/share/opencode/opencode.db", "CREATE TABLE session(time_updated INTEGER);", [
        ("INSERT INTO session VALUES(?)", (int(now.timestamp() * 1000),)),
    ])
    write(".kimi/sessions/one.json", "{}")
    write(".openclaude/settings.json", "{}")
    write(".codeium/windsurf/mcp_config.json", '{"mcpServers":{"demo":{}}}')
    write(".local/share/amp/threads/one.json", "{}")
    write(".config/Code/User/globalStorage/saoudrizwan.claude-dev/tasks/one.json", "{}")
    write(".config/Code/User/globalStorage/rooveterinaryinc.roo-cline/tasks/one.json", "{}")

# Coding Agent Usage Simulator

A Python test harness for the [KylonAI coding-agent usage scanner](https://github.com/KylonAI/coding-agent-usage-report), adapted from upstream commit `c6ddcb9` under the MIT license. This version also detects the Antigravity desktop conversation summaries database when no Antigravity CLI database is available.

## Run the simulation

Use Python 3.9 or newer. No dependency installation is needed.

```sh
python3 -m unittest discover -v
python3 -m scripts.simulate --out-dir synthetic-report
```

Open `synthetic-report/coding-agent-report.html` or inspect the JSON beside it. The simulation generates mock data in a temporary directory and uses it as the scanner's home directory. It does not read real agent histories, require agent installations, or send a report anywhere.

## Coverage

The tests exercise fixture paths for Claude Code, Codex, Hermes, Pi, OpenClaw, Cursor, Gemini CLI, Antigravity, OpenCode, Kimi Code, GLM/OpenClaude, Windsurf, Amp, Cline, and Roo Code. They check detection and supported session counts, Codex prompt and tool-call counts, Antigravity CLI precedence, time-window boundaries, absent Cursor token and cost fields, an empty home directory, and omission of a synthetic private marker from both report formats.

These fixtures cover the scanner's supported formats. They do not guarantee coverage of every app version or account, and a detected tool can provide session metadata or installation details without token or cost data.

## Run against your machine separately

```sh
python3 scripts/scan_usage.py --out-dir report
```

The real scan reads supported local logs and writes aggregate HTML and JSON. Review those files before sharing them. Both report directories are ignored by Git.

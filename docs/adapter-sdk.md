# Adapter Development Guide

AgentScope adapters implement a clean, versioned protocol so contributors can support new coding agents or local gateways without modifying core storage, analytics, or UI code.

## 1. Implement the `AgentAdapter` Protocol

Create a module in `scanner/adapters/<your_agent>.py`:

```python
from scanner.adapters.base import DiscoveryContext, ScanOptions, ScanResult
from scanner.schemas import AdapterHealth, AgentCapabilities, AgentInstallation, ScanCheckpoint

class MyAgentAdapter:
    id = "my_agent"
    name = "My Coding Agent"
    version = "1.0.0"

    def discover(self, ctx: DiscoveryContext) -> list[AgentInstallation]:
        ...

    def capabilities(self, installation: AgentInstallation) -> AgentCapabilities:
        # Mark every capability accurately: supported | partial | experimental | unavailable
        ...

    def scan(
        self,
        installation: AgentInstallation,
        checkpoint: ScanCheckpoint | None = None,
        options: ScanOptions | None = None,
    ) -> ScanResult:
        ...

    def health_check(self, ctx: DiscoveryContext | None = None) -> AdapterHealth:
        ...
```

## 2. Rules for Accurate Telemetry
1. **Never coerce missing values to `0`**. Leave unavailable token or cost fields as `None`.
2. **Use deterministic `sourceRecordId` values** so re-scanning or incremental checkpoints deduplicate via `(agent_id, source_record_id)`.
3. **Use `stream_jsonl_incremental` or `open_sqlite_readonly`** from `scanner/parsers/readers.py` so partial writes, file rotation, and read-only SQLite access are handled safely.
4. **Respect `options.opt_in_content` and `options.excluded_project_ids`**: never persist raw prompt or source code text unless `opt_in_content=True`.
5. **Register and test** in `scanner/adapters/registry.py` with sanitized fixtures in `tests/unit/`.

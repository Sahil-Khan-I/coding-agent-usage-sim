"""Pydantic schemas for AgentScope's unified event model and Adapter SDK."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field

CapabilityStatus = Literal["supported", "partial", "experimental", "unavailable"]

EventType = Literal[
    "model_request",
    "tool_call",
    "tool_result",
    "file_read",
    "file_write",
    "command",
    "error",
    "retry",
    "context_compaction",
    "session_start",
    "session_end",
]

MeasurementType = Literal["observed", "estimated", "simulated"]


class CamelModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True)


class TokenBreakdown(CamelModel):
    input: Optional[int] = None
    output: Optional[int] = None
    cache_read: Optional[int] = Field(default=None, alias="cacheRead")
    cache_write: Optional[int] = Field(default=None, alias="cacheWrite")
    reasoning: Optional[int] = None


class CostBreakdown(CamelModel):
    actual_usd: Optional[float] = Field(default=None, alias="actualUsd")
    estimated_usd: Optional[float] = Field(default=None, alias="estimatedUsd")
    pricing_version: Optional[str] = Field(default=None, alias="pricingVersion")


class UsageEvent(CamelModel):
    id: str
    agent_id: str = Field(alias="agentId")
    provider: Optional[str] = None
    model: Optional[str] = None

    session_id: str = Field(alias="sessionId")
    parent_session_id: Optional[str] = Field(default=None, alias="parentSessionId")
    project_id: Optional[str] = Field(default=None, alias="projectId")

    timestamp: str
    duration_ms: Optional[int] = Field(default=None, alias="durationMs")

    event_type: EventType = Field(alias="eventType")
    tokens: TokenBreakdown = Field(default_factory=TokenBreakdown)
    cost: CostBreakdown = Field(default_factory=CostBreakdown)

    status: Optional[str] = None
    source_record_id: str = Field(alias="sourceRecordId")
    source_schema_version: Optional[str] = Field(default=None, alias="sourceSchemaVersion")

    measurement: MeasurementType = "observed"
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentCapabilities(CamelModel):
    installation_discovery: CapabilityStatus = Field(default="unavailable", alias="installationDiscovery")
    session_history: CapabilityStatus = Field(default="unavailable", alias="sessionHistory")
    input_tokens: CapabilityStatus = Field(default="unavailable", alias="inputTokens")
    output_tokens: CapabilityStatus = Field(default="unavailable", alias="outputTokens")
    cached_tokens: CapabilityStatus = Field(default="unavailable", alias="cachedTokens")
    reasoning_tokens: CapabilityStatus = Field(default="unavailable", alias="reasoningTokens")
    tool_calls: CapabilityStatus = Field(default="unavailable", alias="toolCalls")
    model_identification: CapabilityStatus = Field(default="unavailable", alias="modelIdentification")
    project_identification: CapabilityStatus = Field(default="unavailable", alias="projectIdentification")
    actual_cost: CapabilityStatus = Field(default="unavailable", alias="actualCost")
    quota_information: CapabilityStatus = Field(default="unavailable", alias="quotaInformation")
    live_monitoring: CapabilityStatus = Field(default="unavailable", alias="liveMonitoring")
    historical_import: CapabilityStatus = Field(default="unavailable", alias="historicalImport")
    notes: list[str] = Field(default_factory=list)


class AgentInstallation(CamelModel):
    id: str
    agent_id: str = Field(alias="agentId")
    name: str
    root_path: str = Field(alias="rootPath")
    data_paths: list[str] = Field(default_factory=list, alias="dataPaths")
    detected_version: Optional[str] = Field(default=None, alias="detectedVersion")
    platform: str
    enabled: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class FileCheckpoint(CamelModel):
    path: str
    inode: Optional[int] = None
    size: int = 0
    mtime_ns: int = Field(default=0, alias="mtimeNs")
    byte_offset: int = Field(default=0, alias="byteOffset")
    last_record_id: Optional[str] = Field(default=None, alias="lastRecordId")
    state: dict[str, Any] = Field(default_factory=dict)


class ScanCheckpoint(CamelModel):
    agent_id: str = Field(alias="agentId")
    files: dict[str, FileCheckpoint] = Field(default_factory=dict)
    updated_at: Optional[str] = Field(default=None, alias="updatedAt")


class AdapterHealth(CamelModel):
    agent_id: str = Field(alias="agentId")
    status: Literal["healthy", "degraded", "unavailable"] = "healthy"
    message: str = ""
    checked_at: str = Field(alias="checkedAt")
    unsupported_records: int = Field(default=0, alias="unsupportedRecords")
    corrupted_records: int = Field(default=0, alias="corruptedRecords")


class ScanProgress(CamelModel):
    run_id: str = Field(alias="runId")
    status: Literal["running", "completed", "failed", "cancelled"] = "running"
    mode: Literal["incremental", "full"] = "incremental"
    agents_discovered: int = Field(default=0, alias="agentsDiscovered")
    files_discovered: int = Field(default=0, alias="filesDiscovered")
    files_examined: int = Field(default=0, alias="filesExamined")
    files_read: int = Field(default=0, alias="filesRead")
    sessions_imported: int = Field(default=0, alias="sessionsImported")
    events_processed: int = Field(default=0, alias="eventsProcessed")
    events_inserted: int = Field(default=0, alias="eventsInserted")
    events_updated: int = Field(default=0, alias="eventsUpdated")
    duplicates_skipped: int = Field(default=0, alias="duplicatesSkipped")
    unsupported_records: int = Field(default=0, alias="unsupportedRecords")
    elapsed_ms: int = Field(default=0, alias="elapsedMs")
    current_agent: Optional[str] = Field(default=None, alias="currentAgent")
    diagnostics: list[str] = Field(default_factory=list)
    error: Optional[str] = None

export type CapabilityStatus =
  | "supported"
  | "partial"
  | "experimental"
  | "unavailable";

export type UsageEventType =
  | "model_request"
  | "tool_call"
  | "tool_result"
  | "file_read"
  | "file_write"
  | "command"
  | "error"
  | "retry"
  | "context_compaction"
  | "session_start"
  | "session_end";

export type MeasurementKind = "observed" | "estimated" | "simulated";

export interface UsageEvent {
  id: string;
  agentId: string;
  provider: string | null;
  model: string | null;

  sessionId: string;
  parentSessionId: string | null;
  projectId: string | null;

  timestamp: string;
  durationMs: number | null;

  eventType: UsageEventType;

  tokens: {
    input: number | null;
    output: number | null;
    cacheRead: number | null;
    cacheWrite: number | null;
    reasoning: number | null;
  };

  cost: {
    actualUsd: number | null;
    estimatedUsd: number | null;
    pricingVersion: string | null;
  };

  status: string | null;
  sourceRecordId: string;
  sourceSchemaVersion: string | null;

  measurement: MeasurementKind;

  metadata: Record<string, unknown>;
}

export interface AgentCapabilities {
  installationDiscovery: CapabilityStatus;
  sessionHistory: CapabilityStatus;
  inputTokens: CapabilityStatus;
  outputTokens: CapabilityStatus;
  cachedTokens: CapabilityStatus;
  reasoningTokens: CapabilityStatus;
  toolCalls: CapabilityStatus;
  modelIdentification: CapabilityStatus;
  projectIdentification: CapabilityStatus;
  actualCost: CapabilityStatus;
  quotaInformation: CapabilityStatus;
  liveMonitoring: CapabilityStatus;
  historicalImport: CapabilityStatus;
  notes?: string[];
}

export interface AgentInstallation {
  id: string;
  agentId: string;
  name: string;
  rootPath: string;
  dataPaths: string[];
  detectedVersion: string | null;
  platform: string;
  enabled: boolean;
  capabilities?: AgentCapabilities;
  metadata?: Record<string, unknown>;
}

export interface ScanCheckpoint {
  agentId: string;
  files: Record<
    string,
    {
      path: string;
      inode: number | null;
      size: number;
      mtimeNs: number;
      byteOffset: number;
      lastRecordId: string | null;
    }
  >;
  updatedAt: string | null;
}

export interface AdapterHealth {
  agentId: string;
  status: "healthy" | "degraded" | "unavailable";
  message: string;
  checkedAt: string;
  unsupportedRecords: number;
  corruptedRecords: number;
}

export interface AgentAdapter {
  id: string;
  name: string;
  version: string;
  discover(): Promise<AgentInstallation[]>;
  capabilities(installation: AgentInstallation): Promise<AgentCapabilities>;
  scan(
    installation: AgentInstallation,
    checkpoint?: ScanCheckpoint
  ): AsyncIterable<UsageEvent>;
  healthCheck(): Promise<AdapterHealth>;
}

export interface ScanProgress {
  runId: string;
  status: "running" | "completed" | "failed" | "cancelled";
  agentsDiscovered: number;
  filesExamined: number;
  sessionsImported: number;
  eventsProcessed: number;
  unsupportedRecords: number;
  elapsedMs: number;
  currentAgent: string | null;
  error: string | null;
}

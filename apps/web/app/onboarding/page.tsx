"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, Lock, Radar, Sparkles, ArrowRight, ShieldCheck } from "lucide-react";
import type { ScanProgress } from "@agentscope/schemas";
import { apiGet, apiPost } from "@/lib/api";
import { ShellFrame } from "@/components/ShellFrame";

interface DiscoveredAgent {
  id: string;
  agentId: string;
  name: string;
  rootPath: string;
  capabilities: Record<string, string | string[]>;
}

export default function OnboardingPage() {
  const router = useRouter();
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [discovered, setDiscovered] = useState<DiscoveredAgent[]>([]);
  const [progress, setProgress] = useState<ScanProgress | null>(null);
  const [summary, setSummary] = useState<{
    sessions: number;
    inputTokens: number | null;
    outputTokens: number | null;
    topAgent: string | null;
    topProject: string | null;
    insight: string | null;
  } | null>(null);

  const handleDiscover = async () => {
    const res = await apiGet<{ discovered: DiscoveredAgent[] }>("/api/discover");
    setDiscovered(res.discovered);
    setStep(2);
  };

  const handleStartScan = () => {
    setStep(3);
    setProgress({
      runId: "onboarding",
      status: "running",
      agentsDiscovered: discovered.length,
      filesExamined: 0,
      sessionsImported: 0,
      eventsProcessed: 0,
      unsupportedRecords: 0,
      elapsedMs: 0,
      currentAgent: "Starting...",
      error: null,
    });
    // Persist consent first
    apiPost("/api/scan", { consentGranted: true, agentIds: [] }).catch(() => {});

    const es = new EventSource("/api/scan/stream");
    es.onmessage = async (ev) => {
      const data = JSON.parse(ev.data) as ScanProgress;
      setProgress(data);
      if (data.status === "completed") {
        es.close();
        const [ov, projs, ins] = await Promise.all([
          apiGet<{ totals: { sessions: number; inputTokens: number | null; outputTokens: number | null }; agents: Array<{ agentId: string }> }>("/api/overview"),
          apiGet<{ projects: Array<{ name: string }> }>("/api/projects"),
          apiGet<{ insights: Array<{ title: string }> }>("/api/insights"),
        ]);
        setSummary({
          sessions: ov.totals.sessions,
          inputTokens: ov.totals.inputTokens,
          outputTokens: ov.totals.outputTokens,
          topAgent: ov.agents[0]?.agentId || null,
          topProject: projs.projects[0]?.name || null,
          insight: ins.insights[0]?.title || null,
        });
        setStep(4);
      }
    };
  };

  const handleSeedDemo = async () => {
    await apiPost("/api/demo/seed");
    router.push("/?sim=1");
  };

  return (
    <ShellFrame>
      <div className="max-w-3xl mx-auto py-6">
        <div className="flex items-center gap-2 text-xs text-[var(--ink-muted)] mb-6">
          {[1, 2, 3, 4].map((n) => (
            <div key={n} className="flex items-center gap-2">
              <span
                className={`w-6 h-6 rounded-full flex items-center justify-center font-mono-tech text-xs font-semibold ${
                  step >= n ? "bg-[var(--sage)] text-[var(--sage-ink)]" : "bg-[var(--surface-inset)] text-[var(--ink-faint)]"
                }`}
              >
                {n}
              </span>
              {n < 4 && <span className="w-8 h-px bg-[var(--border)]" />}
            </div>
          ))}
        </div>

        {step === 1 && (
          <div className="panel-surface p-8">
            <span className="pastel-pill pill-sage mb-3">
              <Lock className="w-3.5 h-3.5" />
              100% Local-First · Read-Only
            </span>
            <h1 className="text-3xl font-semibold tracking-tight">See where your AI actually goes.</h1>
            <p className="mt-3 text-sm text-[var(--ink-muted)] leading-relaxed">
              AgentScope reads supported local usage logs from your installed coding agents and processes everything on
              your machine into a local SQLite database. Nothing is uploaded, and raw prompts or code snippets are
              never stored unless you explicitly opt in.
            </p>
            <div className="mt-5 grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs text-[var(--ink-muted)]">
              <div className="p-3 rounded-lg bg-[var(--surface-inset)]">
                <strong className="text-[var(--ink)] block mb-1">Targeted discovery only</strong>
                Inspects known agent directories (~/.claude, ~/.codex, ~/.gemini, IDE storage) — never scans your whole home directory.
              </div>
              <div className="p-3 rounded-lg bg-[var(--surface-inset)]">
                <strong className="text-[var(--ink)] block mb-1">No credentials accessed</strong>
                Never touches cookies, Keychain, SSH keys, .env secrets, or authentication tokens.
              </div>
            </div>
            <div className="mt-6 flex flex-wrap gap-3">
              <button type="button" onClick={handleDiscover} className="btn-tactile btn-tactile-primary">
                <Radar className="w-4 h-4" />
                Approve &amp; Discover Installed Agents
              </button>
              <button type="button" onClick={handleSeedDemo} className="btn-tactile">
                <Sparkles className="w-4 h-4" />
                Explore Interactive Demo Instead
              </button>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="panel-surface p-8">
            <h1 className="text-2xl font-semibold">Detected Coding Agents</h1>
            <p className="mt-1 text-sm text-[var(--ink-muted)]">
              Found {discovered.length} supported installation(s) in known local paths.
            </p>

            {discovered.length === 0 ? (
              <div className="mt-5 p-4 rounded-xl bg-[var(--surface-inset)] text-sm text-[var(--ink-muted)]">
                No supported local agent logs were detected yet. You can add custom log directories in Settings or explore the clearly labeled interactive demo.
              </div>
            ) : (
              <div className="mt-5 divide-y divide-[var(--border)] border border-[var(--border)] rounded-xl overflow-hidden">
                {discovered.map((d) => (
                  <div key={d.id} className="p-4 bg-[var(--surface)] flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <div className="font-semibold text-sm">{d.name}</div>
                      <div className="font-mono-tech text-xs text-[var(--ink-muted)]">{d.rootPath}</div>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <span className="pastel-pill pill-sage">
                        sessions: {String(d.capabilities.sessionHistory)}
                      </span>
                      <span className="pastel-pill pill-sky">
                        tokens: {String(d.capabilities.inputTokens)}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}

            <div className="mt-6 flex flex-wrap gap-3">
              {discovered.length > 0 && (
                <button type="button" onClick={handleStartScan} className="btn-tactile btn-tactile-primary">
                  Import Historical Usage
                  <ArrowRight className="w-4 h-4" />
                </button>
              )}
              <button type="button" onClick={handleSeedDemo} className="btn-tactile">
                <Sparkles className="w-4 h-4" />
                Load Simulated Demo
              </button>
            </div>
          </div>
        )}

        {step === 3 && progress && (
          <div className="panel-surface p-8">
            <h1 className="text-2xl font-semibold">Importing Local Telemetry</h1>
            <p className="mt-1 text-sm text-[var(--ink-muted)]">
              Streaming logs incrementally with checkpoint deduplication ({progress.currentAgent || "finishing"}).
            </p>
            <div className="mt-6 grid grid-cols-2 sm:grid-cols-3 gap-4">
              {[
                ["Agents discovered", progress.agentsDiscovered],
                ["Files examined", progress.filesExamined],
                ["Sessions imported", progress.sessionsImported],
                ["Events processed", progress.eventsProcessed],
                ["Unsupported records", progress.unsupportedRecords],
                ["Elapsed", `${progress.elapsedMs}ms`],
              ].map(([k, v]) => (
                <div key={String(k)} className="p-3 rounded-lg bg-[var(--surface-inset)]">
                  <div className="text-xs text-[var(--ink-muted)]">{k}</div>
                  <div className="text-xl font-semibold num-tabular mt-1">{String(v)}</div>
                </div>
              ))}
            </div>
          </div>
        )}

        {step === 4 && summary && (
          <div className="panel-surface p-8">
            <span className="pastel-pill pill-sage mb-3">
              <CheckCircle2 className="w-3.5 h-3.5" />
              First Usage Report Ready
            </span>
            <h1 className="text-2xl font-semibold">Your Local AI Observatory is Ready</h1>
            <div className="mt-5 grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="p-3 rounded-lg bg-[var(--surface-inset)]">
                <div className="text-xs text-[var(--ink-muted)]">Sessions imported</div>
                <div className="text-xl font-semibold num-tabular mt-1">{summary.sessions.toLocaleString()}</div>
              </div>
              <div className="p-3 rounded-lg bg-[var(--surface-inset)]">
                <div className="text-xs text-[var(--ink-muted)]">Most-used agent</div>
                <div className="text-base font-semibold mt-1">{summary.topAgent || "None"}</div>
              </div>
              <div className="p-3 rounded-lg bg-[var(--surface-inset)]">
                <div className="text-xs text-[var(--ink-muted)]">Top project</div>
                <div className="text-base font-semibold mt-1 truncate">{summary.topProject || "Unassigned"}</div>
              </div>
              <div className="p-3 rounded-lg bg-[var(--surface-inset)]">
                <div className="text-xs text-[var(--ink-muted)]">Observed I/O tokens</div>
                <div className="text-base font-semibold num-tabular mt-1">
                  {((summary.inputTokens || 0) + (summary.outputTokens || 0)).toLocaleString()}
                </div>
              </div>
            </div>
            {summary.insight && (
              <div className="mt-4 p-4 rounded-xl bg-[var(--sage)]/45 border border-[var(--border)] text-sm flex items-center gap-2">
                <ShieldCheck className="w-4 h-4 shrink-0" />
                <span>Initial finding: <strong>{summary.insight}</strong></span>
              </div>
            )}
            <div className="mt-6">
              <button type="button" onClick={() => router.push("/")} className="btn-tactile btn-tactile-primary">
                Open Observatory Dashboard
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}
      </div>
    </ShellFrame>
  );
}

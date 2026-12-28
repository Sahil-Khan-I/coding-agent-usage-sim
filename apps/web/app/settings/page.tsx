"use client";

import { useCallback, useEffect, useState } from "react";
import { FolderPlus, Trash2, ShieldAlert, Check } from "lucide-react";
import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from "@/lib/api";
import { ShellFrame } from "@/components/ShellFrame";

interface SettingsResponse {
  consentGranted: boolean;
  optInContentInspection: boolean;
  customDirectories: string[];
  branding: { appName: string; accentLabel?: string };
  watcherPaused: boolean;
  installations: Array<{ id: string; agentId: string; name: string; rootPath: string; enabled: boolean }>;
}

export default function SettingsPage() {
  const [data, setData] = useState<SettingsResponse | null>(null);
  const [dirInput, setDirInput] = useState("");
  const [dirError, setDirError] = useState<string | null>(null);
  const [brandName, setBrandName] = useState("AgentScope");
  const [optInContent, setOptInContent] = useState(false);
  const [apiBudget, setApiBudget] = useState("");
  const [actualBudget, setActualBudget] = useState("");
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [res, bud] = await Promise.all([
      apiGet<SettingsResponse>("/api/settings"),
      apiGet<{ monthlyApiEquivLimitUsd: number | null; monthlyActualSpendLimitUsd: number | null }>("/api/settings/budgets").catch(() => null),
    ]);
    setData(res);
    setBrandName(res.branding?.appName || "AgentScope");
    setOptInContent(res.optInContentInspection);
    if (bud) {
      setApiBudget(bud.monthlyApiEquivLimitUsd != null ? String(bud.monthlyApiEquivLimitUsd) : "");
      setActualBudget(bud.monthlyActualSpendLimitUsd != null ? String(bud.monthlyActualSpendLimitUsd) : "");
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const toggleAgent = async (agentId: string, enabled: boolean) => {
    await apiPatch(`/api/agents/${encodeURIComponent(agentId)}`, { enabled });
    load();
  };

  const addDir = async (e: React.FormEvent) => {
    e.preventDefault();
    setDirError(null);
    try {
      await apiPost("/api/settings/custom-dirs", { path: dirInput });
      setDirInput("");
      load();
    } catch (err) {
      setDirError(err instanceof Error ? err.message : "Invalid directory");
    }
  };

  const removeDir = async (path: string) => {
    await apiDelete(`/api/settings/custom-dirs?path=${encodeURIComponent(path)}`);
    load();
  };

  const saveBranding = async () => {
    await Promise.all([
      apiPut("/api/settings/branding", {
        appName: brandName.trim() || "AgentScope",
        optInContentInspection: optInContent,
      }),
      apiPut("/api/settings/budgets", {
        monthlyApiEquivLimitUsd: apiBudget.trim() ? Number(apiBudget) : null,
        monthlyActualSpendLimitUsd: actualBudget.trim() ? Number(actualBudget) : null,
        alertsEnabled: true,
      }),
    ]);
    setSavedMsg("Saved configuration.");
    setTimeout(() => setSavedMsg(null), 2500);
    load();
  };

  const purgeData = async () => {
    await apiDelete("/api/data");
    load();
  };

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Settings, Privacy &amp; Scan Scope</h1>
        <p className="text-sm text-[var(--ink-muted)] mt-1">
          Configure discovered agents, custom log directories, local-only opt-in inspection, branding, and data deletion.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <section className="lg:col-span-6 panel-surface p-5 space-y-4">
          <h2 className="text-base font-semibold">Discovered Agents</h2>
          {!data || data.installations.length === 0 ? (
            <div className="text-xs text-[var(--ink-muted)]">No installations persisted yet. Run Discover or Rescan.</div>
          ) : (
            <div className="divide-y divide-[var(--border)]">
              {data.installations.map((inst) => (
                <div key={inst.id} className="py-2.5 flex items-center justify-between gap-3 text-sm">
                  <div className="min-w-0">
                    <div className="font-medium">{inst.name}</div>
                    <div className="font-mono-tech text-xs text-[var(--ink-muted)] truncate">{inst.rootPath}</div>
                  </div>
                  <label className="inline-flex items-center gap-2 text-xs cursor-pointer shrink-0">
                    <input
                      type="checkbox"
                      checked={inst.enabled}
                      onChange={(e) => toggleAgent(inst.agentId, e.target.checked)}
                      className="accent-[var(--accent)]"
                    />
                    Enabled
                  </label>
                </div>
              ))}
            </div>
          )}

          <div className="pt-4 border-t border-[var(--border)]">
            <h3 className="text-sm font-semibold mb-2">Custom Log Directories</h3>
            <form onSubmit={addDir} className="flex gap-2 mb-2">
              <input
                value={dirInput}
                onChange={(e) => setDirInput(e.target.value)}
                placeholder="/path/to/custom/agent-logs"
                className="flex-1 px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs font-mono-tech"
              />
              <button type="submit" className="btn-tactile text-xs">
                <FolderPlus className="w-3.5 h-3.5" />
                Add
              </button>
            </form>
            {dirError && <div className="text-xs text-[var(--danger)] mb-2">{dirError}</div>}
            <div className="space-y-1.5">
              {(data?.customDirectories || []).map((d) => (
                <div key={d} className="flex items-center justify-between px-3 py-1.5 rounded-lg bg-[var(--surface-inset)] text-xs font-mono-tech">
                  <span className="truncate">{d}</span>
                  <button type="button" onClick={() => removeDir(d)} className="text-[var(--ink-faint)] hover:text-[var(--danger)] cursor-pointer">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section className="lg:col-span-6 panel-surface p-5 space-y-5 h-fit">
          <div>
            <h2 className="text-base font-semibold mb-3">Branding &amp; Privacy Controls</h2>
            <label className="block text-xs mb-3">
              <span className="text-[var(--ink-muted)] block mb-1">Configurable Application Name</span>
              <input
                value={brandName}
                onChange={(e) => setBrandName(e.target.value)}
                className="w-full px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-sm"
              />
            </label>

            <label className="flex items-start gap-2.5 text-xs cursor-pointer p-3 rounded-lg bg-[var(--surface-inset)]">
              <input
                type="checkbox"
                checked={optInContent}
                onChange={(e) => setOptInContent(e.target.checked)}
                className="accent-[var(--accent)] mt-0.5"
              />
              <div>
                <div className="font-semibold text-[var(--ink)]">Opt-in local prompt preview inspection</div>
                <div className="text-[var(--ink-muted)] mt-0.5">
                  Disabled by default. When enabled, stores short truncated previews locally during subsequent scans. Never exported in datasets or reports.
                </div>
              </div>
            </label>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mt-3">
              <label className="block text-xs">
                <span className="text-[var(--ink-muted)] block mb-1">Monthly API-Equiv Threshold (USD)</span>
                <input
                  type="number"
                  min="0"
                  step="1"
                  value={apiBudget}
                  onChange={(e) => setApiBudget(e.target.value)}
                  placeholder="e.g. 150"
                  className="w-full px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-sm font-mono-tech"
                />
              </label>
              <label className="block text-xs">
                <span className="text-[var(--ink-muted)] block mb-1">Monthly Actual Spend Threshold (USD)</span>
                <input
                  type="number"
                  min="0"
                  step="1"
                  value={actualBudget}
                  onChange={(e) => setActualBudget(e.target.value)}
                  placeholder="e.g. 60"
                  className="w-full px-3 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-sm font-mono-tech"
                />
              </label>
            </div>

            <div className="mt-3 flex items-center gap-3">
              <button type="button" onClick={saveBranding} className="btn-tactile btn-tactile-primary text-xs">
                <Check className="w-3.5 h-3.5" />
                Save Preferences
              </button>
              {savedMsg && <span className="text-xs text-[var(--accent)]">{savedMsg}</span>}
            </div>
          </div>

          <div className="pt-4 border-t border-[var(--border)]">
            <h3 className="text-sm font-semibold text-[var(--danger)] flex items-center gap-1.5 mb-2">
              <ShieldAlert className="w-4 h-4" />
              Delete All Local Telemetry
            </h3>
            <p className="text-xs text-[var(--ink-muted)] mb-3">
              Removes all imported events, sessions, rollups, projects, and incremental checkpoints from the local SQLite database. Source agent logs are never modified.
            </p>
            <button type="button" onClick={purgeData} className="btn-tactile text-xs text-[var(--danger)]">
              <Trash2 className="w-3.5 h-3.5" />
              Delete Imported Data
            </button>
          </div>
        </section>
      </div>
    </ShellFrame>
  );
}

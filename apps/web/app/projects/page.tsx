"use client";

import { useCallback, useEffect, useState } from "react";
import { FolderGit2, GitCommitHorizontal, EyeOff, Check } from "lucide-react";
import { formatTokens, formatUsd } from "@agentscope/analytics";
import { apiGet, apiPatch, buildFilterQueryString } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";

interface ProjectRow {
  projectId: string;
  name: string;
  alias: string | null;
  excluded: boolean;
  sessions: number;
  activeDays: number;
  agentsUsed: number;
  requests: number;
  errors: number;
  inputTokens: number;
  outputTokens: number;
  cacheReadTokens: number;
  estimatedUsd: number;
}

interface ProjectDetail {
  projectId: string;
  name: string;
  alias: string | null;
  agents: Array<{ agentId: string; events: number }>;
  models: Array<{ model: string; events: number }>;
  repeatedFiles: Array<{ fileName: string; reads: number }>;
  gitCorrelationNote: string;
  gitCommits: Array<{ hash: string; date: string; subject: string }>;
}

export default function ProjectsPage() {
  const { filters } = useGlobalFilters();
  const [projects, setProjects] = useState<ProjectRow[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [aliasInput, setAliasInput] = useState("");
  const [gitPath, setGitPath] = useState("");

  const load = useCallback(async () => {
    const qs = buildFilterQueryString(filters);
    const res = await apiGet<{ projects: ProjectRow[] }>(`/api/projects${qs}`);
    setProjects(res.projects);
    if (!selectedId && res.projects[0]) {
      setSelectedId(res.projects[0].projectId);
    }
  }, [filters, selectedId]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!selectedId) return;
    const qs = gitPath.trim() ? `?gitRepoPath=${encodeURIComponent(gitPath.trim())}` : "";
    apiGet<ProjectDetail>(`/api/projects/${encodeURIComponent(selectedId)}${qs}`)
      .then((d) => {
        setDetail(d);
        setAliasInput(d.alias || d.name);
      })
      .catch(() => setDetail(null));
  }, [selectedId, gitPath]);

  const saveAlias = async () => {
    if (!selectedId) return;
    await apiPatch(`/api/projects/${encodeURIComponent(selectedId)}`, { alias: aliasInput.trim() || null });
    load();
  };

  const toggleExclude = async (p: ProjectRow) => {
    await apiPatch(`/api/projects/${encodeURIComponent(p.projectId)}`, { excluded: !p.excluded });
    load();
  };

  return (
    <ShellFrame onScanCompleted={load}>
      <div className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Project Intelligence</h1>
        <p className="text-sm text-[var(--ink-muted)] mt-1">
          Sessions grouped by workspace hash. Assign public-safe aliases or exclude sensitive repositories from scans.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <section className="lg:col-span-7 panel-surface overflow-hidden">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-[var(--ink-faint)] border-b border-[var(--border)] bg-[var(--surface-raised)]">
                <th className="py-2.5 px-4 font-medium">Project</th>
                <th className="py-2.5 px-3 font-medium text-right">Sessions</th>
                <th className="py-2.5 px-3 font-medium text-right">Days</th>
                <th className="py-2.5 px-3 font-medium text-right">Tokens</th>
                <th className="py-2.5 px-4 font-medium text-right">API-Equiv</th>
              </tr>
            </thead>
            <tbody>
              {projects.length === 0 ? (
                <tr>
                  <td colSpan={5} className="py-10 text-center text-sm text-[var(--ink-muted)]">
                    No project-attributed events found.
                  </td>
                </tr>
              ) : (
                projects.map((p) => (
                  <tr
                    key={p.projectId}
                    onClick={() => setSelectedId(p.projectId)}
                    className={`border-b border-[var(--border)] last:border-0 cursor-pointer ${
                      selectedId === p.projectId ? "bg-[var(--surface-inset)]" : "hover:bg-[var(--surface-inset)]/50"
                    }`}
                  >
                    <td className="py-2.5 px-4">
                      <div className="font-medium flex items-center gap-2">
                        <FolderGit2 className="w-4 h-4 text-[var(--ink-muted)]" />
                        <span>{p.name}</span>
                        {p.excluded && <span className="pastel-pill pill-peach">Excluded</span>}
                      </div>
                      <div className="font-mono-tech text-[11px] text-[var(--ink-faint)]">{p.projectId}</div>
                    </td>
                    <td className="py-2.5 px-3 text-right num-tabular">{p.sessions}</td>
                    <td className="py-2.5 px-3 text-right num-tabular">{p.activeDays}</td>
                    <td className="py-2.5 px-3 text-right num-tabular">
                      {formatTokens(p.inputTokens + p.outputTokens + p.cacheReadTokens)}
                    </td>
                    <td className="py-2.5 px-4 text-right num-tabular font-semibold">{formatUsd(p.estimatedUsd)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </section>

        <section className="lg:col-span-5 panel-surface p-5 h-fit">
          {!detail ? (
            <div className="text-sm text-[var(--ink-muted)]">Select a project to inspect activity &amp; Git context.</div>
          ) : (
            <div className="space-y-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h2 className="text-base font-semibold">{detail.name}</h2>
                  <div className="font-mono-tech text-xs text-[var(--ink-faint)]">{detail.projectId}</div>
                </div>
                {projects.find((x) => x.projectId === detail.projectId) && (
                  <button
                    type="button"
                    onClick={() => toggleExclude(projects.find((x) => x.projectId === detail.projectId)!)}
                    className="btn-tactile text-xs"
                  >
                    <EyeOff className="w-3.5 h-3.5" />
                    Toggle Exclude
                  </button>
                )}
              </div>

              <div className="flex gap-2">
                <input
                  value={aliasInput}
                  onChange={(e) => setAliasInput(e.target.value)}
                  placeholder="Privacy-safe project alias"
                  className="flex-1 px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs"
                />
                <button type="button" onClick={saveAlias} className="btn-tactile text-xs">
                  <Check className="w-3.5 h-3.5" />
                  Save Alias
                </button>
              </div>

              {detail.repeatedFiles.length > 0 && (
                <div>
                  <div className="text-xs font-semibold text-[var(--ink-muted)] mb-1.5">Most Read Files</div>
                  <div className="flex flex-wrap gap-1.5">
                    {detail.repeatedFiles.map((f) => (
                      <span key={f.fileName} className="pastel-pill pill-sky font-mono-tech">
                        {f.fileName} ({f.reads}x)
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div className="pt-3 border-t border-[var(--border)]">
                <div className="text-xs font-semibold text-[var(--ink-muted)] mb-1.5 flex items-center gap-1.5">
                  <GitCommitHorizontal className="w-3.5 h-3.5" />
                  Optional Read-Only Git Correlation
                </div>
                <p className="text-[11px] text-[var(--ink-faint)] mb-2">{detail.gitCorrelationNote}</p>
                <input
                  value={gitPath}
                  onChange={(e) => setGitPath(e.target.value)}
                  placeholder="/path/to/local/git/repo"
                  className="w-full px-2.5 py-1.5 rounded-lg border border-[var(--border)] bg-[var(--surface)] text-xs font-mono-tech mb-2"
                />
                {detail.gitCommits.length > 0 && (
                  <div className="space-y-1.5 max-h-48 overflow-y-auto text-xs">
                    {detail.gitCommits.map((c) => (
                      <div key={c.hash} className="flex items-start gap-2">
                        <span className="font-mono-tech text-[var(--ink-faint)]">{c.hash}</span>
                        <span className="truncate">{c.subject}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          )}
        </section>
      </div>
    </ShellFrame>
  );
}

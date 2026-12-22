"use client";

import { useCallback, useEffect, useState } from "react";
import { BookOpen, Download, Plus, Save, Trash2 } from "lucide-react";
import { apiDelete, apiGet, apiPost } from "@/lib/api";
import { useGlobalFilters } from "@/hooks/useGlobalFilters";
import { ShellFrame } from "@/components/ShellFrame";

interface NotebookCell {
  id: string;
  kind: "markdown" | "observation";
  content: string;
}

interface NotebookItem {
  id: string;
  title: string;
  description: string;
  datasetVersion: string;
  pricingVersion: string;
  filters: Record<string, unknown>;
  cells: NotebookCell[];
  assumptions: string[];
  missingDataSummary: string;
  updatedAt: string;
}

export default function NotebooksPage() {
  const { filters } = useGlobalFilters();
  const [list, setList] = useState<NotebookItem[]>([]);
  const [selected, setSelected] = useState<NotebookItem | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    const res = await apiGet<{ notebooks: NotebookItem[] }>("/api/notebooks");
    setList(res.notebooks);
    if (!selected && res.notebooks.length > 0) setSelected(res.notebooks[0]);
  }, [selected]);

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const createNew = () => {
    const nb: NotebookItem = {
      id: `nb_${Date.now().toString(36)}`,
      title: "Untitled Investigation",
      description: "Reproducible local telemetry analysis.",
      datasetVersion: "1.0",
      pricingVersion: "2026.12.2",
      filters: { ...filters },
      cells: [{ id: `c_${Date.now()}`, kind: "markdown", content: "## Observation\n\nRecord your findings, assumptions, and limitations here." }],
      assumptions: ["API-equivalent valuation uses public list rates; subscriptions tracked separately."],
      missingDataSummary: "Unpriced preview models remain null.",
      updatedAt: new Date().toISOString(),
    };
    setSelected(nb);
    setList((prev) => [nb, ...prev]);
  };

  const saveCurrent = async () => {
    if (!selected) return;
    await apiPost("/api/notebooks", selected);
    setSavedMsg("Saved locally");
    setTimeout(() => setSavedMsg(null), 1800);
    load();
  };

  const removeCurrent = async () => {
    if (!selected) return;
    await apiDelete(`/api/notebooks/${encodeURIComponent(selected.id)}`);
    setSelected(null);
    load();
  };

  const exportMarkdown = () => {
    if (!selected) return;
    const md = [
      `# ${selected.title}`,
      "",
      `> Dataset v${selected.datasetVersion} · Pricing v${selected.pricingVersion} · Updated ${selected.updatedAt}`,
      "",
      selected.description,
      "",
      ...selected.cells.map((c) => c.content + "\n"),
      "## Assumptions",
      ...selected.assumptions.map((a) => `- ${a}`),
      "",
      "## Missing Data",
      selected.missingDataSummary || "None recorded.",
    ].join("\n");
    const blob = new Blob([md], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${selected.id}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <ShellFrame>
      <div className="flex flex-wrap items-end justify-between gap-3 mb-6">
        <div>
          <h1 className="font-editorial text-3xl font-semibold">Research Notebooks</h1>
          <p className="text-xs text-[var(--ink-muted)] mt-1">
            Save reproducible Markdown investigations with pinned filter state, pricing registry version, and explicit assumptions.
          </p>
        </div>
        <button type="button" onClick={createNew} className="btn-tactile btn-tactile-primary">
          <Plus className="w-3.5 h-3.5" />
          New Notebook
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <aside className="lg:col-span-3 panel-surface p-3 space-y-1.5 h-fit">
          {list.length === 0 ? (
            <div className="p-4 text-xs text-[var(--ink-muted)] text-center">No saved notebooks yet.</div>
          ) : (
            list.map((nb) => (
              <button
                key={nb.id}
                type="button"
                onClick={() => setSelected(nb)}
                className={`w-full text-left px-3 py-2 rounded-lg text-xs cursor-pointer transition-colors ${
                  selected?.id === nb.id ? "bg-[var(--sage)] text-[var(--sage-ink)] font-semibold" : "hover:bg-[var(--surface-inset)]"
                }`}
              >
                <div className="truncate flex items-center gap-1.5">
                  <BookOpen className="w-3.5 h-3.5 shrink-0" />
                  {nb.title}
                </div>
                <div className="text-[10px] opacity-70 font-mono-tech mt-0.5">v{nb.pricingVersion}</div>
              </button>
            ))
          )}
        </aside>

        <section className="lg:col-span-9 panel-surface p-5">
          {selected ? (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-[var(--border)]">
                <input
                  value={selected.title}
                  onChange={(e) => setSelected({ ...selected, title: e.target.value })}
                  className="font-editorial text-2xl font-semibold bg-transparent border-none outline-none flex-1 min-w-[200px]"
                />
                <div className="flex flex-wrap items-center gap-2">
                  {savedMsg && <span className="pastel-pill pill-mint">{savedMsg}</span>}
                  <button type="button" onClick={exportMarkdown} className="btn-tactile">
                    <Download className="w-3.5 h-3.5" />
                    Export MD
                  </button>
                  <button type="button" onClick={saveCurrent} className="btn-tactile btn-tactile-primary">
                    <Save className="w-3.5 h-3.5" />
                    Save
                  </button>
                  <button type="button" onClick={removeCurrent} className="btn-tactile btn-tactile-danger" aria-label="Delete notebook">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              <textarea
                value={selected.description}
                onChange={(e) => setSelected({ ...selected, description: e.target.value })}
                rows={2}
                placeholder="Short summary of the investigation..."
                className="w-full p-2.5 text-xs rounded-lg border border-[var(--border)] bg-[var(--surface-inset)]"
              />

              <div className="space-y-3">
                {selected.cells.map((cell, i) => (
                  <div key={cell.id} className="space-y-1">
                    <div className="text-[10px] font-semibold uppercase tracking-wider text-[var(--ink-faint)]">Cell {i + 1} · {cell.kind}</div>
                    <textarea
                      value={cell.content}
                      onChange={(e) => {
                        const next = [...selected.cells];
                        next[i] = { ...cell, content: e.target.value };
                        setSelected({ ...selected, cells: next });
                      }}
                      rows={5}
                      className="w-full p-3 text-xs font-mono-tech rounded-lg border border-[var(--border)] bg-[var(--surface)]"
                    />
                  </div>
                ))}
                <button
                  type="button"
                  onClick={() =>
                    setSelected({
                      ...selected,
                      cells: [...selected.cells, { id: `c_${Date.now()}`, kind: "observation", content: "" }],
                    })
                  }
                  className="btn-tactile text-xs"
                >
                  <Plus className="w-3.5 h-3.5" />
                  Add Markdown Cell
                </button>
              </div>

              <div className="pt-3 border-t border-[var(--border)] text-[11px] font-mono-tech text-[var(--ink-faint)]">
                Pinned filters: {JSON.stringify(selected.filters)} · Registry v{selected.pricingVersion}
              </div>
            </div>
          ) : (
            <div className="py-16 text-center text-sm text-[var(--ink-muted)]">
              Create a new research notebook to document reproducible findings locally.
            </div>
          )}
        </section>
      </div>
    </ShellFrame>
  );
}

"use client";

import { useCallback, useMemo } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import type { GlobalFilterParams } from "@/lib/api";

function isoLocalDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}

export function resolvePresetDates(
  preset: GlobalFilterParams["preset"],
  customFrom?: string,
  customTo?: string
): { dateFrom?: string; dateTo?: string } {
  const now = new Date();
  const today = isoLocalDate(now);
  if (preset === "today") return { dateFrom: today, dateTo: today };
  if (preset === "yesterday") {
    const y = new Date(now);
    y.setDate(y.getDate() - 1);
    const ys = isoLocalDate(y);
    return { dateFrom: ys, dateTo: ys };
  }
  if (preset === "7d") {
    const s = new Date(now);
    s.setDate(s.getDate() - 6);
    return { dateFrom: isoLocalDate(s), dateTo: today };
  }
  if (preset === "30d") {
    const s = new Date(now);
    s.setDate(s.getDate() - 29);
    return { dateFrom: isoLocalDate(s), dateTo: today };
  }
  if (preset === "month") {
    const s = new Date(now.getFullYear(), now.getMonth(), 1);
    return { dateFrom: isoLocalDate(s), dateTo: today };
  }
  if (preset === "custom") {
    return { dateFrom: customFrom || undefined, dateTo: customTo || undefined };
  }
  return {};
}

export function useGlobalFilters() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  const filters = useMemo<GlobalFilterParams>(() => {
    const rawPreset = (searchParams.get("range") || "all") as GlobalFilterParams["preset"];
    const validPresets = new Set(["today", "yesterday", "7d", "30d", "month", "all", "custom"]);
    const preset = validPresets.has(rawPreset) ? rawPreset : "all";
    const customFrom = searchParams.get("from") || undefined;
    const customTo = searchParams.get("to") || undefined;
    const { dateFrom, dateTo } = resolvePresetDates(preset, customFrom, customTo);
    return {
      preset,
      dateFrom,
      dateTo,
      agentId: searchParams.get("agent") || undefined,
      model: searchParams.get("model") || undefined,
      projectId: searchParams.get("project") || undefined,
      includeSimulated: searchParams.get("sim") === "1",
    };
  }, [searchParams]);

  const setFilters = useCallback(
    (patch: Partial<GlobalFilterParams>) => {
      const next = new URLSearchParams(searchParams.toString());
      if (patch.preset !== undefined) next.set("range", patch.preset);
      if ("dateFrom" in patch) {
        if (patch.dateFrom) next.set("from", patch.dateFrom);
        else next.delete("from");
      }
      if ("dateTo" in patch) {
        if (patch.dateTo) next.set("to", patch.dateTo);
        else next.delete("to");
      }
      if ("agentId" in patch) {
        if (patch.agentId) next.set("agent", patch.agentId);
        else next.delete("agent");
      }
      if ("model" in patch) {
        if (patch.model) next.set("model", patch.model);
        else next.delete("model");
      }
      if ("projectId" in patch) {
        if (patch.projectId) next.set("project", patch.projectId);
        else next.delete("project");
      }
      if ("includeSimulated" in patch) {
        if (patch.includeSimulated) next.set("sim", "1");
        else next.delete("sim");
      }
      const q = next.toString();
      router.replace(q ? `${pathname}?${q}` : pathname, { scroll: false });
    },
    [pathname, router, searchParams]
  );

  const linkWithFilters = useCallback(
    (targetPath: string) => {
      const q = searchParams.toString();
      return q ? `${targetPath}?${q}` : targetPath;
    },
    [searchParams]
  );

  return { filters, setFilters, linkWithFilters };
}

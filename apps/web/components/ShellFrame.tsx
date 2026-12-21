"use client";

import { Suspense, type ReactNode } from "react";
import { MotionConfig } from "motion/react";
import { ObservatoryShell } from "@/components/ObservatoryShell";

export function ShellFrame({
  children,
  onScanCompleted,
}: {
  children: ReactNode;
  onScanCompleted?: () => void;
}) {
  return (
    <MotionConfig reducedMotion="user">
      <Suspense fallback={<div className="min-h-screen bg-[var(--canvas)]" />}>
        <ObservatoryShell onScanCompleted={onScanCompleted}>{children}</ObservatoryShell>
      </Suspense>
    </MotionConfig>
  );
}

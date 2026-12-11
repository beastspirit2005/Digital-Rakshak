"use client";

import React from "react";
import { BrandLogo } from "@/components/brand-logo";
import { cn } from "@/lib/utils";

export interface RakshakPageLoaderProps {
  /** Text status badge shown beneath the shield crest */
  statusLabel?: string;
  /** Secondary monospace telemetry sub-label */
  subtitle?: string;
  /** Surface visual preset matching route layout theme */
  variant?: "auto" | "dark";
  /** "fullscreen" covers viewport; "contained" fits cleanly inside a dashboard or card frame */
  mode?: "fullscreen" | "contained";
  className?: string;
}

export function RakshakPageLoader({
  statusLabel = "Initialising Sovereign Shield",
  subtitle = "NATIONAL CYBER DEFENSE GRID",
  variant = "auto",
  mode = "fullscreen",
  className,
}: RakshakPageLoaderProps) {
  const isDarkSurface = variant === "dark";

  return (
    <div
      role="status"
      aria-live="polite"
      aria-label={statusLabel}
      className={cn(
        "relative flex flex-col items-center justify-center overflow-hidden select-none",
        mode === "fullscreen"
          ? "fixed inset-0 z-[95] min-h-screen w-full"
          : "w-full min-h-[60vh] rounded-card py-16 px-6",
        isDarkSurface
          ? "bg-[#050D12] text-[#E7EEF3]"
          : "bg-bg text-ink",
        className
      )}
    >
      {/* Subtle Tactical Cyber Grid & Ambient Corner Glows */}
      <div
        aria-hidden="true"
        className={cn(
          "bg-cyber-grid",
          !isDarkSurface && "opacity-[0.035] invert dark:invert-0"
        )}
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -top-24 left-1/2 -translate-x-1/2 h-72 w-72 rounded-full bg-amber-500/12 blur-[90px]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-24 left-1/2 -translate-x-1/2 h-72 w-72 rounded-full bg-emerald-500/12 blur-[90px]"
      />

      {/* Core Sovereign Radar Emblem */}
      <div className="relative z-10 flex flex-col items-center text-center px-6 max-w-sm">
        <div className="relative flex items-center justify-center w-32 h-32 mb-6">
          {/* Outer Clockwise Saffron Dashed Orbit */}
          <div
            aria-hidden="true"
            className={cn(
              "dr-orbit-cw absolute inset-0 rounded-full border-2 border-dashed",
              isDarkSurface ? "border-amber-400/45" : "border-amber-500/45"
            )}
          />

          {/* Middle Counter-Rotating Emerald Sweep Ring */}
          <div
            aria-hidden="true"
            className={cn(
              "dr-orbit-ccw absolute inset-2.5 rounded-full border-2 border-transparent",
              isDarkSurface
                ? "border-t-emerald-400/80 border-r-emerald-400/25"
                : "border-t-emerald-500/80 border-r-emerald-500/25"
            )}
          />

          {/* Ambient Shield Glow */}
          <div
            aria-hidden="true"
            className="absolute inset-5 rounded-full bg-gradient-to-tr from-amber-500/20 via-transparent to-emerald-500/20 blur-md animate-pulse"
          />

          {/* Inner Glassmorphic Crest Holder with Vertical Scan Sweep */}
          <div
            className={cn(
              "relative z-10 flex items-center justify-center w-20 h-20 rounded-2xl border overflow-hidden shadow-lg",
              isDarkSurface
                ? "bg-[#0B151D]/95 border-white/15 shadow-black/50"
                : "bg-surface/95 border-line shadow-card"
            )}
          >
            <BrandLogo size={50} glow />
            <div
              aria-hidden="true"
              className="dr-scan-beam pointer-events-none absolute inset-x-0 top-0 h-8 bg-gradient-to-b from-transparent via-amber-400/25 to-emerald-400/20"
            />
          </div>
        </div>

        {/* Wordmark */}
        <div className="flex items-center gap-1.5 text-xl sm:text-2xl font-black tracking-tight leading-none">
          <span>Digital</span>
          <span className="text-amber-500">Rakshak</span>
        </div>

        {/* Telemetry Status Badge */}
        <div
          className={cn(
            "mt-3 inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full border text-xs font-medium",
            isDarkSurface
              ? "bg-white/[0.04] border-white/10 text-[#CBD5E1]"
              : "bg-surface-2/80 border-line text-ink-2"
          )}
        >
          <span
            aria-hidden="true"
            className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"
          />
          <span>{statusLabel}</span>
        </div>

        {/* Animated Tricolor Progress Bar */}
        <div
          aria-hidden="true"
          className={cn(
            "mt-4 w-52 h-1 rounded-full overflow-hidden",
            isDarkSurface ? "bg-white/10" : "bg-surface-3"
          )}
        >
          <div className="dr-progress-sweep h-full w-2/3 rounded-full bg-gradient-to-r from-[#FF7A00] via-[#F59E0B] to-[#00D27F]" />
        </div>

        {/* Monospace Sub-Label */}
        {subtitle && (
          <p
            className={cn(
              "mt-3 text-[10px] font-mono font-semibold tracking-[0.22em] uppercase",
              isDarkSurface ? "text-[#8293AA]" : "text-ink-3"
            )}
          >
            {subtitle}
          </p>
        )}
      </div>
    </div>
  );
}

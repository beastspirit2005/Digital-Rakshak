"use client";

import React from "react";
import { Activity, AlertTriangle, CheckCircle2, XCircle } from "lucide-react";
import { PlatformPulse } from "@/types/guardian";
import { cn } from "@/lib/utils";

interface PulseIndicatorProps {
  pulse: PlatformPulse | null;
  loading?: boolean;
}

export function PulseIndicator({ pulse, loading }: PulseIndicatorProps) {
  if (loading || !pulse) {
    return (
      <div className="flex items-center justify-between p-4 rounded-xl border border-border bg-card animate-pulse">
        <div className="flex items-center gap-3">
          <div className="h-4 w-4 rounded-full bg-muted-foreground/30" />
          <div className="h-5 w-32 bg-muted rounded" />
        </div>
        <div className="h-4 w-24 bg-muted rounded" />
      </div>
    );
  }

  const statusColors = {
    HEALTHY: "bg-emerald-500/10 border-emerald-500/30 text-emerald-500",
    DEGRADED: "bg-amber-500/10 border-amber-500/30 text-amber-500",
    CRITICAL: "bg-rose-500/10 border-rose-500/30 text-rose-500",
    UNKNOWN: "bg-slate-500/10 border-slate-500/30 text-slate-400",
  };

  const badgeDots = {
    HEALTHY: "bg-emerald-500",
    DEGRADED: "bg-amber-500",
    CRITICAL: "bg-rose-500 animate-ping",
    UNKNOWN: "bg-slate-400",
  };

  const icons = {
    HEALTHY: <CheckCircle2 className="h-5 w-5 text-emerald-500" />,
    DEGRADED: <AlertTriangle className="h-5 w-5 text-amber-500" />,
    CRITICAL: <XCircle className="h-5 w-5 text-rose-500" />,
    UNKNOWN: <Activity className="h-5 w-5 text-slate-400" />,
  };

  return (
    <div
      className={cn(
        "flex flex-col sm:flex-row sm:items-center justify-between p-4 sm:p-5 rounded-xl border transition-all shadow-sm",
        statusColors[pulse.overall_status] || statusColors.UNKNOWN
      )}
    >
      <div className="flex items-center gap-3">
        <div className="relative flex items-center justify-center">
          <span className={cn("h-3 w-3 rounded-full", badgeDots[pulse.overall_status])} />
        </div>
        <div className="flex items-center gap-2">
          {icons[pulse.overall_status]}
          <span className="font-bold text-base sm:text-lg tracking-wide uppercase">
            Platform {pulse.overall_status}
          </span>
        </div>
      </div>

      <div className="mt-3 sm:mt-0 flex items-center gap-4 text-xs sm:text-sm font-medium">
        <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-background/50 border border-current">
          <span>Active Incidents:</span>
          <span className="font-bold">{pulse.active_incident_count}</span>
        </div>
        {pulse.p0_count > 0 && (
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-rose-500/20 text-rose-400 border border-rose-500/40">
            <span>P0:</span>
            <span className="font-bold">{pulse.p0_count}</span>
          </div>
        )}
        {pulse.p1_count > 0 && (
          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-amber-500/20 text-amber-400 border border-amber-500/40">
            <span>P1:</span>
            <span className="font-bold">{pulse.p1_count}</span>
          </div>
        )}
        <span className="text-muted-foreground text-xs hidden md:inline">
          Last Pulse: {new Date(pulse.generated_at).toLocaleTimeString()}
        </span>
      </div>
    </div>
  );
}

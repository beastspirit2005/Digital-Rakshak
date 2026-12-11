"use client";

import React, { useState } from "react";
import { Link2, ShieldCheck, CheckCircle, AlertOctagon, Terminal, ChevronDown, ChevronRight } from "lucide-react";
import { IncidentTimelineEntry } from "@/types/guardian";
import { cn } from "@/lib/utils";

interface HashChainVisualizerProps {
  timeline: IncidentTimelineEntry[];
}

export function HashChainVisualizer({ timeline }: HashChainVisualizerProps) {
  const [expandedIndex, setExpandedIndex] = useState<number | null>(null);

  const getEventBadge = (type: string) => {
    switch (type) {
      case "INCIDENT_OPEN":
        return "bg-rose-500/10 text-rose-400 border-rose-500/30";
      case "DIAGNOSIS":
        return "bg-blue-500/10 text-blue-400 border-blue-500/30";
      case "PROPOSAL":
        return "bg-purple-500/10 text-purple-400 border-purple-500/30";
      case "APPROVAL":
        return "bg-emerald-500/10 text-emerald-400 border-emerald-500/30";
      case "REJECTION":
        return "bg-rose-500/10 text-rose-400 border-rose-500/30";
      case "ACTION":
        return "bg-amber-500/10 text-amber-400 border-amber-500/30";
      case "VERIFY_PASS":
        return "bg-emerald-500/10 text-emerald-400 border-emerald-500/30";
      case "VERIFY_FAIL":
        return "bg-rose-500/10 text-rose-400 border-rose-500/30";
      case "RESOLVED":
        return "bg-emerald-500/20 text-emerald-300 border-emerald-500/40 font-bold";
      default:
        return "bg-slate-500/10 text-slate-400 border-slate-500/30";
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between pb-2 border-b border-border">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <ShieldCheck className="h-4 w-4 text-emerald-400" />
          <span>Cryptographic SHA-256 Audit Chain ({timeline.length} events)</span>
        </div>
        <span className="text-[11px] font-mono text-muted-foreground">Genesis: 00000000...0000</span>
      </div>

      <div className="relative pl-6 space-y-6 before:absolute before:left-2 before:top-2 before:bottom-2 before:w-0.5 before:bg-border/60">
        {timeline.map((entry, idx) => {
          const isExpanded = expandedIndex === idx;
          return (
            <div key={entry.id} className="relative group">
              {/* Node indicator */}
              <div className="absolute -left-[27px] top-1.5 h-3.5 w-3.5 rounded-full border-2 border-background bg-primary group-hover:scale-125 transition-all shadow-sm" />

              <div className="p-3.5 rounded-lg border border-border bg-card/60 hover:border-primary/40 transition-all text-xs">
                <div
                  className="flex items-center justify-between cursor-pointer"
                  onClick={() => setExpandedIndex(isExpanded ? null : idx)}
                >
                  <div className="flex items-center gap-2">
                    <span
                      className={cn(
                        "px-2 py-0.5 rounded text-[10px] font-bold uppercase border",
                        getEventBadge(entry.event_type)
                      )}
                    >
                      {entry.event_type}
                    </span>
                    <span className="font-semibold">{entry.engine_name || entry.actor || "GuardianCore"}</span>
                  </div>
                  <div className="flex items-center gap-2 text-muted-foreground">
                    <span className="font-mono text-[11px]">{new Date(entry.created_at).toLocaleTimeString()}</span>
                    {isExpanded ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                  </div>
                </div>

                {/* Hashes preview */}
                <div className="mt-2.5 pt-2 border-t border-border/40 font-mono text-[10px] space-y-1">
                  <div className="flex items-center gap-1.5 text-muted-foreground truncate">
                    <Link2 className="h-3 w-3 text-muted-foreground/60 shrink-0" />
                    <span className="text-muted-foreground/70">prev:</span>
                    <span className="truncate">{entry.previous_hash}</span>
                  </div>
                  <div className="flex items-center gap-1.5 text-primary/80 truncate font-semibold">
                    <ShieldCheck className="h-3 w-3 text-primary shrink-0" />
                    <span>hash:</span>
                    <span className="truncate">{entry.event_hash}</span>
                  </div>
                </div>

                {/* Expanded Payload */}
                {isExpanded && (
                  <div className="mt-3 pt-3 border-t border-border/50">
                    <div className="flex items-center gap-1.5 text-muted-foreground mb-1.5 font-semibold text-[11px]">
                      <Terminal className="h-3.5 w-3.5" />
                      <span>Event Payload</span>
                    </div>
                    <pre className="p-2.5 rounded bg-muted/60 text-[11px] font-mono overflow-x-auto text-foreground">
                      {JSON.stringify(entry.payload, null, 2)}
                    </pre>
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

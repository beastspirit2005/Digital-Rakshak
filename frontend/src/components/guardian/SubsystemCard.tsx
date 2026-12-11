"use client";

import React from "react";
import { Database, Server, Zap, Cpu, HardDrive, ShieldCheck, Clock } from "lucide-react";
import { SubsystemStatus } from "@/types/guardian";
import { cn } from "@/lib/utils";

interface SubsystemCardProps {
  status: SubsystemStatus;
}

export function SubsystemCard({ status }: SubsystemCardProps) {
  const getSubsystemIcon = (name: string) => {
    const n = name.toLowerCase();
    if (n.includes("postgres") || n.includes("db") || n.includes("database")) return <Database className="h-5 w-5 text-blue-500" />;
    if (n.includes("redis")) return <Zap className="h-5 w-5 text-red-500" />;
    if (n.includes("neo4j") || n.includes("graph")) return <Server className="h-5 w-5 text-emerald-500" />;
    if (n.includes("ai") || n.includes("groq") || n.includes("ollama")) return <Cpu className="h-5 w-5 text-purple-500" />;
    if (n.includes("outbox")) return <HardDrive className="h-5 w-5 text-amber-500" />;
    return <ShieldCheck className="h-5 w-5 text-primary" />;
  };

  const statusBadge = {
    HEALTHY: "bg-emerald-500/10 text-emerald-500 border-emerald-500/20",
    DEGRADED: "bg-amber-500/10 text-amber-500 border-amber-500/20",
    DOWN: "bg-rose-500/10 text-rose-500 border-rose-500/20",
    UNKNOWN: "bg-slate-500/10 text-slate-400 border-slate-500/20",
  };

  return (
    <div className="p-4 rounded-xl border border-border bg-card/60 backdrop-blur-sm shadow-sm hover:border-primary/40 transition-all flex flex-col justify-between">
      <div>
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-lg bg-muted/60 border border-border">
              {getSubsystemIcon(status.subsystem)}
            </div>
            <div>
              <h4 className="font-semibold text-sm capitalize">{status.subsystem}</h4>
              <span className="text-[11px] text-muted-foreground flex items-center gap-1">
                <Clock className="h-3 w-3" />
                {status.latency_ms ? `${status.latency_ms} ms` : "Healthy"}
              </span>
            </div>
          </div>
          <span
            className={cn(
              "text-[10px] uppercase font-bold px-2 py-0.5 rounded-full border",
              statusBadge[status.status] || statusBadge.UNKNOWN
            )}
          >
            {status.status}
          </span>
        </div>

        {status.error_message && (
          <p className="text-xs text-rose-400 bg-rose-500/10 border border-rose-500/20 p-2 rounded-md mb-2 truncate">
            {status.error_message}
          </p>
        )}
      </div>

      {status.metrics && Object.keys(status.metrics).length > 0 && (
        <div className="pt-2 border-t border-border/40 grid grid-cols-2 gap-2 text-[11px] text-muted-foreground">
          {Object.entries(status.metrics).slice(0, 4).map(([k, v]) => (
            <div key={k} className="flex justify-between truncate">
              <span className="capitalize">{k.replace(/_/g, " ")}:</span>
              <span className="font-mono text-foreground font-medium ml-1">
                {typeof v === "number" ? Math.round(v * 100) / 100 : String(v)}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

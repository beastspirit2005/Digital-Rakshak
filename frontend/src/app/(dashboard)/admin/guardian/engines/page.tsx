"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  Sliders,
  RotateCw,
  Cpu,
  ShieldCheck,
  CheckCircle2,
  Clock,
  Layers,
  Info,
} from "lucide-react";

import { guardianApi } from "@/services/guardianApi";
import { GuardianEngineInfo } from "@/types/guardian";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export default function GuardianEnginesPage() {
  const [engines, setEngines] = useState<GuardianEngineInfo[]>([]);
  const [loading, setLoading] = useState(true);
  const [updating, setUpdating] = useState<string | null>(null);

  const fetchEngines = async () => {
    setLoading(true);
    try {
      const data = await guardianApi.getEngines();
      setEngines(data);
    } catch (err) {
      console.error("Failed to load engines:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchEngines();
  }, []);

  const handleAutonomyChange = async (engineName: string, newLevel: string) => {
    setUpdating(engineName);
    try {
      await guardianApi.updateEngineAutonomy(engineName, newLevel);
      await fetchEngines();
    } catch (err: any) {
      alert(`Failed to update autonomy level: ${err?.message || err}`);
    } finally {
      setUpdating(null);
    }
  };

  return (
    <div className="space-y-6 max-w-7xl mx-auto p-4 sm:p-6 lg:p-8">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Link href="/admin/guardian">
            <Button variant="secondary" size="sm" className="h-9 w-9 p-0 rounded-xl">
              <ArrowLeft className="h-4 w-4" />
            </Button>
          </Link>
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Guardian Engine Registry</h1>
            <p className="text-xs text-muted-foreground">
              Configure autonomy governance levels (L0–L3) and inspect live engine telemetry
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Button variant="secondary" size="sm" onClick={fetchEngines} className="flex items-center gap-1.5">
            <RotateCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </Button>
        </div>
      </div>

      {/* Autonomy Level Guide Banner */}
      <div className="p-4 rounded-xl border border-primary/20 bg-primary/5 text-xs text-muted-foreground grid grid-cols-1 md:grid-cols-4 gap-3">
        <div className="space-y-1">
          <span className="font-bold text-foreground block">L0: Observe Only</span>
          <span>Collects signals and logs metrics. Zero actions permitted.</span>
        </div>
        <div className="space-y-1">
          <span className="font-bold text-foreground block">L1: Recommend</span>
          <span>Diagnoses failures and submits proposals. Requires human approval.</span>
        </div>
        <div className="space-y-1">
          <span className="font-bold text-foreground block">L2: Controlled Recovery</span>
          <span>Auto-executes pre-approved low-risk actions. High risk requires approval.</span>
        </div>
        <div className="space-y-1">
          <span className="font-bold text-foreground block">L3: Governed Autonomy</span>
          <span>Permits governed intervention with non-bypass safeguards enforced.</span>
        </div>
      </div>

      {/* Engine Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {engines.map((e) => (
          <div
            key={e.id}
            className="p-5 rounded-xl border border-border bg-card/60 backdrop-blur-sm shadow-sm space-y-4"
          >
            <div className="flex items-start justify-between">
              <div className="flex items-center gap-3">
                <div className="p-2.5 rounded-lg bg-primary/10 border border-primary/20 text-primary">
                  <Cpu className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-bold text-base capitalize">{e.engine_name}</h3>
                  <span className="text-[11px] text-muted-foreground font-mono">v{e.version}</span>
                </div>
              </div>

              <span
                className={cn(
                  "px-2.5 py-0.5 rounded-full text-[10px] font-bold uppercase border",
                  e.status === "ACTIVE"
                    ? "bg-emerald-500/10 text-emerald-400 border-emerald-500/30"
                    : "bg-slate-500/10 text-slate-400 border-slate-500/30"
                )}
              >
                {e.status}
              </span>
            </div>

            <p className="text-xs text-muted-foreground">
              {e.description || "Supervisory engine participating in the Guardian resilience loop."}
            </p>

            <div className="pt-3 border-t border-border/40 flex items-center justify-between text-xs">
              <div className="flex items-center gap-1.5 text-muted-foreground">
                <Clock className="h-3.5 w-3.5" />
                <span>Last heartbeat:</span>
                <span className="font-mono text-foreground">
                  {e.last_heartbeat ? new Date(e.last_heartbeat).toLocaleTimeString() : "Pending"}
                </span>
              </div>

              {/* Autonomy Level Selector */}
              <div className="flex items-center gap-2">
                <span className="font-semibold text-muted-foreground">Autonomy:</span>
                <select
                  value={e.autonomy_level}
                  disabled={updating === e.engine_name}
                  onChange={(ev) => handleAutonomyChange(e.engine_name, ev.target.value)}
                  className="p-1 rounded-md border border-border bg-background font-mono font-bold text-primary focus:outline-none"
                >
                  <option value="L0">L0 (Observe)</option>
                  <option value="L1">L1 (Recommend)</option>
                  <option value="L2">L2 (Controlled)</option>
                  <option value="L3">L3 (Governed)</option>
                </select>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  ShieldAlert,
  Activity,
  AlertTriangle,
  RotateCw,
  Sliders,
  CheckCircle2,
  Clock,
  Layers,
  ArrowRight,
  Zap,
} from "lucide-react";

import { guardianApi } from "@/services/guardianApi";
import { PlatformPulse, IncidentSummary, RecoveryPlanSummary } from "@/types/guardian";
import { PulseIndicator } from "@/components/guardian/PulseIndicator";
import { SubsystemCard } from "@/components/guardian/SubsystemCard";
import { Button } from "@/components/ui/button";

export default function GuardianCommandCenterPage() {
  const [pulse, setPulse] = useState<PlatformPulse | null>(null);
  const [incidents, setIncidents] = useState<IncidentSummary[]>([]);
  const [pendingPlans, setPendingPlans] = useState<RecoveryPlanSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const fetchData = async () => {
    try {
      setRefreshing(true);
      const [pulseData, incidentsData, plansData] = await Promise.all([
        guardianApi.getPulse().catch(() => null),
        guardianApi.getIncidents({ limit: 5 }).catch(() => []),
        guardianApi.getRecoveryPlans({ status: "PENDING_APPROVAL", limit: 5 }).catch(() => []),
      ]);
      setPulse(pulseData);
      setIncidents(incidentsData);
      setPendingPlans(plansData);
    } catch (err) {
      console.error("Failed to fetch Guardian pulse:", err);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  useEffect(() => {
    fetchData();
    const interval = setInterval(fetchData, 15000); // 15s auto-refresh
    return () => clearInterval(interval);
  }, []);

  return (
    <div className="space-y-6 max-w-7xl mx-auto p-4 sm:p-6 lg:p-8">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-primary/10 border border-primary/20 text-primary">
              <ShieldAlert className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight">Rakshak Guardian</h1>
              <p className="text-xs sm:text-sm text-muted-foreground">
                Autonomous Platform Resilience & Supervisory Intelligence
              </p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2.5">
          <Button
            variant="secondary"
            size="sm"
            onClick={fetchData}
            disabled={refreshing}
            className="flex items-center gap-1.5"
          >
            <RotateCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </Button>
          <Link href="/admin/guardian/swarms">
            <Button variant="secondary" size="sm" className="flex items-center gap-1.5">
              <Layers className="h-4 w-4" />
              <span>Swarm Supervision</span>
            </Button>
          </Link>
          <Link href="/admin/guardian/engines">
            <Button variant="primary" size="sm" className="flex items-center gap-1.5">
              <Sliders className="h-4 w-4" />
              <span>Engines & Autonomy</span>
            </Button>
          </Link>
        </div>
      </div>

      {/* Real-Time Platform Pulse Indicator */}
      <PulseIndicator pulse={pulse} loading={loading} />

      {/* Subsystems Health Grid */}
      <div>
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-base font-bold flex items-center gap-2">
            <Layers className="h-4 w-4 text-primary" />
            <span>Supervised Subsystems</span>
          </h2>
          <span className="text-xs text-muted-foreground">
            {pulse?.subsystems?.length || 0} active probes
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
          {pulse?.subsystems && pulse.subsystems.length > 0 ? (
            pulse.subsystems.map((sub) => (
              <SubsystemCard key={sub.subsystem} status={sub} />
            ))
          ) : (
            <div className="col-span-full p-8 text-center rounded-xl border border-border bg-card/40 text-muted-foreground text-sm">
              No subsystems telemetry reported in current cycle.
            </div>
          )}
        </div>
      </div>

      {/* Two Column Grid: Pending Governance Approvals & Active Incidents Feed */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Pending Approvals */}
        <div className="p-5 rounded-xl border border-border bg-card/60 backdrop-blur-sm space-y-4 shadow-sm flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between pb-3 border-b border-border">
              <div className="flex items-center gap-2 font-bold text-sm">
                <AlertTriangle className="h-4 w-4 text-amber-500" />
                <span>Pending Human Approvals ({pendingPlans.length})</span>
              </div>
              <Link
                href="/admin/guardian/recovery"
                className="text-xs text-primary hover:underline flex items-center gap-1"
              >
                <span>View all</span>
                <ArrowRight className="h-3 w-3" />
              </Link>
            </div>

            <div className="mt-3 space-y-2.5">
              {pendingPlans.length > 0 ? (
                pendingPlans.map((plan) => (
                  <div
                    key={plan.id}
                    className="p-3 rounded-lg border border-amber-500/30 bg-amber-500/5 text-xs flex items-center justify-between"
                  >
                    <div>
                      <div className="font-mono font-bold text-foreground">{plan.action_type}</div>
                      <div className="text-muted-foreground text-[11px]">
                        Engine: {plan.proposed_by_engine} • Risk: {plan.risk_level}
                      </div>
                    </div>
                    <Link href={`/admin/guardian/recovery`}>
                      <Button size="sm" variant="secondary" className="h-7 text-xs border-amber-500/40">
                        Review
                      </Button>
                    </Link>
                  </div>
                ))
              ) : (
                <div className="py-6 text-center text-xs text-muted-foreground flex flex-col items-center gap-1.5">
                  <CheckCircle2 className="h-6 w-6 text-emerald-500/70" />
                  <span>No actions waiting in approval gate.</span>
                </div>
              )}
            </div>
          </div>

          <div className="pt-3 border-t border-border/40 text-[11px] text-muted-foreground flex justify-between">
            <span>Autonomy Guardrails Active</span>
            <span className="font-mono">L0–L3 Policy Enforced</span>
          </div>
        </div>

        {/* Recent Incidents Feed */}
        <div className="p-5 rounded-xl border border-border bg-card/60 backdrop-blur-sm space-y-4 shadow-sm flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between pb-3 border-b border-border">
              <div className="flex items-center gap-2 font-bold text-sm">
                <Activity className="h-4 w-4 text-primary" />
                <span>Recent Platform Incidents</span>
              </div>
              <Link
                href="/admin/guardian/incidents"
                className="text-xs text-primary hover:underline flex items-center gap-1"
              >
                <span>Incident Registry</span>
                <ArrowRight className="h-3 w-3" />
              </Link>
            </div>

            <div className="mt-3 space-y-2.5">
              {incidents.length > 0 ? (
                incidents.map((inc) => (
                  <Link key={inc.id} href={`/admin/guardian/incidents/${inc.id}`}>
                    <div className="p-3 rounded-lg border border-border bg-background/60 hover:border-primary/40 transition-all text-xs flex items-center justify-between group">
                      <div>
                        <div className="font-semibold text-foreground group-hover:text-primary transition-colors truncate max-w-[280px]">
                          #{inc.incident_number} {inc.title}
                        </div>
                        <div className="text-[11px] text-muted-foreground flex items-center gap-2 mt-0.5">
                          <span className="font-bold text-amber-400">{inc.severity}</span>
                          <span>•</span>
                          <span>{inc.status}</span>
                        </div>
                      </div>
                      <span className="text-[10px] font-mono text-muted-foreground">
                        {new Date(inc.detected_at).toLocaleTimeString()}
                      </span>
                    </div>
                  </Link>
                ))
              ) : (
                <div className="py-6 text-center text-xs text-muted-foreground flex flex-col items-center gap-1.5">
                  <CheckCircle2 className="h-6 w-6 text-emerald-500/70" />
                  <span>Zero active operational incidents.</span>
                </div>
              )}
            </div>
          </div>

          <div className="pt-3 border-t border-border/40 text-[11px] text-muted-foreground flex justify-between">
            <span>Cryptographic Chain: Enabled</span>
            <span className="font-mono">SHA-256 Tamper-Evident</span>
          </div>
        </div>
      </div>
    </div>
  );
}

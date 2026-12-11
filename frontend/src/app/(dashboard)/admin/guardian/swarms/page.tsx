"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Layers, RotateCw, ShieldAlert, ShieldCheck, AlertTriangle, RefreshCcw } from "lucide-react";

import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader, Inset } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Rise } from "@/components/ui/motion";
import { useToast } from "@/components/ui/toast";
import { guardianApi } from "@/services/guardianApi";
import { formatApiError } from "@/lib/api";
import type { GuardianSwarmSummary } from "@/types/platform";

export default function GuardianSwarmsSupervisionPage() {
  const toast = useToast();
  const [swarms, setSwarms] = useState<GuardianSwarmSummary[]>([]);
  const [certified, setCertified] = useState<boolean>(false);
  const [reachable, setReachable] = useState<boolean>(true);
  const [loading, setLoading] = useState(true);
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const loadSwarms = async () => {
    try {
      setLoading(true);
      const data = await guardianApi.getSupervisedSwarms();
      setSwarms(data.swarms || []);
      setCertified(Boolean(data.guardian_certified));
      setReachable(data.guardian_reachable !== false);
    } catch (err) {
      toast("danger", formatApiError(err, "Unable to fetch Guardian supervised swarms."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const data = await guardianApi.getSupervisedSwarms();
        if (!active) return;
        setSwarms(data.swarms || []);
        setCertified(Boolean(data.guardian_certified));
        setReachable(data.guardian_reachable !== false);
      } catch (err) {
        if (active) toast("danger", formatApiError(err, "Unable to fetch Guardian supervised swarms."));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [toast]);

  const handleModeChange = async (swarmKey: string, mode: "ACTIVE" | "STANDBY" | "ISOLATED") => {
    setBusyKey(swarmKey);
    try {
      await guardianApi.isolateSupervisedSwarm(swarmKey, {
        execution_mode: mode,
        reason: `Admin set execution mode to ${mode} via Guardian Swarm Supervision`,
      });
      toast("success", `${swarmKey} set to ${mode}.`);
      await loadSwarms();
    } catch (err) {
      toast("warning", formatApiError(err, "Guardian L0 lock or policy prevented this mode transition."));
    } finally {
      setBusyKey(null);
    }
  };

  const handleFailover = async (swarmKey: string) => {
    setBusyKey(swarmKey);
    try {
      await guardianApi.triggerSwarmFailover(swarmKey, {
        reason: "Manual controlled failover triggered from Guardian Swarm console",
      });
      toast("success", `Failover evaluated/executed for ${swarmKey}.`);
      await loadSwarms();
    } catch (err) {
      toast("warning", formatApiError(err, "Failover blocked (L0 Observe or no eligible standby version)."));
    } finally {
      setBusyKey(null);
    }
  };

  const handleRollback = async (swarmKey: string) => {
    setBusyKey(swarmKey);
    try {
      await guardianApi.rollbackSupervisedSwarm(swarmKey, {
        reason: "Controlled version rollback initiated by administrator",
      });
      toast("success", `Rollback completed for ${swarmKey}.`);
      await loadSwarms();
    } catch (err) {
      toast("warning", formatApiError(err, "Rollback rejected (L0 Observe or no prior version)."));
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="space-y-6 pt-2">
      <Rise>
        <div className="mb-2">
          <Link href="/admin/guardian" className="inline-flex items-center gap-1.5 text-xs text-ink-3 hover:text-ink">
            <ArrowLeft className="w-3.5 h-3.5" />
            Back to Rakshak Guardian
          </Link>
        </div>
        <PageHeader
          title="Guardian Swarm Supervision"
          sub="Circuit breakers, standby failover readiness, execution mode isolation, and rollback governance across registered RAIC swarms."
          icon={Layers}
          tone="accent"
          badge={certified ? { label: "Certified L2+", tone: "success" } : { label: "L0 Observe Locked", tone: "warning" }}
          actions={
            <Button variant="secondary" size="sm" onClick={loadSwarms} loading={loading}>
              <RotateCw className="w-4 h-4 mr-1" />
              Refresh
            </Button>
          }
        />
      </Rise>

      {!reachable && (
        <Inset className="p-4 border border-danger/30 bg-danger/10 text-xs text-danger flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          Guardian supervisory service is currently unreachable; Digital Rakshak platform routes continue unaffected.
        </Inset>
      )}

      {!certified && (
        <Inset className="p-4 border border-amber-500/30 bg-amber-500/10 text-xs text-ink-2 flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 text-amber-400 shrink-0" />
          Guardian is enforcing L0 Observe-Only certification lock (`GUARDIAN_CERTIFIED=false`). Mutating failover/rollback recovery actions remain gated server-side.
        </Inset>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {swarms.length === 0 && !loading ? (
          <Card className="col-span-full p-8 text-center text-sm text-ink-3">
            No swarm state synchronized to Guardian yet. Bootstrap the canonical registry on{" "}
            <Link href="/admin/swarms" className="text-accent-text underline">
              Swarms & Registry
            </Link>{" "}
            first.
          </Card>
        ) : (
          swarms.map((sw) => (
            <Card key={sw.swarm_key}>
              <CardHeader
                title={sw.name || sw.swarm_key}
                sub={<span className="font-mono">{sw.swarm_key} • {sw.category} • v{sw.current_version}</span>}
                action={
                  <Badge tone={sw.health_status === "HEALTHY" ? "success" : sw.health_status === "DEGRADED" ? "warning" : "danger"}>
                    <ShieldCheck className="w-3 h-3 mr-1" />
                    {sw.health_status}
                  </Badge>
                }
              />
              <div className="px-5 py-4 space-y-4 text-xs">
                <div className="grid grid-cols-3 gap-2">
                  <Inset className="p-2.5">
                    <div className="text-ink-3 text-[10px] uppercase">Mode</div>
                    <div className="font-mono font-bold text-ink mt-0.5">{sw.execution_mode}</div>
                  </Inset>
                  <Inset className="p-2.5">
                    <div className="text-ink-3 text-[10px] uppercase">Circuit Breaker</div>
                    <div className="font-mono font-bold text-ink mt-0.5">{sw.circuit_state} ({sw.consecutive_failures} fails)</div>
                  </Inset>
                  <Inset className="p-2.5">
                    <div className="text-ink-3 text-[10px] uppercase">Security Eval</div>
                    <div className="font-mono font-bold text-ink mt-0.5">{sw.security_evaluation_status}</div>
                  </Inset>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {(sw.capabilities || []).map((cap) => (
                    <span key={cap} className="px-2 py-0.5 rounded-pill border border-line bg-surface-2 font-mono text-[10px] text-ink-2">
                      {cap}
                    </span>
                  ))}
                </div>

                <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-line">
                  <Button
                    size="sm"
                    variant={sw.execution_mode === "ACTIVE" ? "primary" : "secondary"}
                    disabled={busyKey === sw.swarm_key}
                    onClick={() => handleModeChange(sw.swarm_key, "ACTIVE")}
                  >
                    Active
                  </Button>
                  <Button
                    size="sm"
                    variant={sw.execution_mode === "STANDBY" ? "primary" : "secondary"}
                    disabled={busyKey === sw.swarm_key}
                    onClick={() => handleModeChange(sw.swarm_key, "STANDBY")}
                  >
                    Standby
                  </Button>
                  <Button
                    size="sm"
                    variant={sw.execution_mode === "ISOLATED" ? "danger" : "secondary"}
                    disabled={busyKey === sw.swarm_key}
                    onClick={() => handleModeChange(sw.swarm_key, "ISOLATED")}
                  >
                    Isolate
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={busyKey === sw.swarm_key}
                    onClick={() => handleFailover(sw.swarm_key)}
                  >
                    <RefreshCcw className="w-3.5 h-3.5 mr-1" />
                    Failover
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busyKey === sw.swarm_key}
                    onClick={() => handleRollback(sw.swarm_key)}
                  >
                    Rollback
                  </Button>
                </div>
              </div>
            </Card>
          ))
        )}
      </div>
    </div>
  );
}

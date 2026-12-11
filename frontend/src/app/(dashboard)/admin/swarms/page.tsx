"use client";

import { useEffect, useState } from "react";
import { Cpu, Layers, RefreshCw, Sparkles, ShieldCheck } from "lucide-react";

import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader, Inset } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Rise } from "@/components/ui/motion";
import { useToast } from "@/components/ui/toast";
import { platformApi } from "@/services/platformApi";
import { formatApiError } from "@/lib/api";
import type { RegisteredAgent, RegisteredSwarm } from "@/types/platform";

export default function SwarmsAndRegistryPage() {
  const toast = useToast();
  const [swarms, setSwarms] = useState<RegisteredSwarm[]>([]);
  const [agents, setAgents] = useState<RegisteredAgent[]>([]);
  const [loading, setLoading] = useState(true);
  const [bootstrapping, setBootstrapping] = useState(false);
  const [updatingKey, setUpdatingKey] = useState<string | null>(null);

  const loadData = async () => {
    try {
      setLoading(true);
      const [sRes, aRes] = await Promise.all([
        platformApi.listSwarms(),
        platformApi.listAgents(),
      ]);
      setSwarms(sRes.swarms || []);
      setAgents(aRes.agents || []);
    } catch (err) {
      toast("danger", formatApiError(err, "Failed to load Agent & Swarm Registry."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [sRes, aRes] = await Promise.all([
          platformApi.listSwarms(),
          platformApi.listAgents(),
        ]);
        if (!active) return;
        setSwarms(sRes.swarms || []);
        setAgents(aRes.agents || []);
      } catch (err) {
        if (active) toast("danger", formatApiError(err, "Failed to load Agent & Swarm Registry."));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [toast]);

  const handleBootstrap = async () => {
    setBootstrapping(true);
    try {
      await platformApi.bootstrapRegistry();
      toast("success", "Canonical 6-swarm and 12-agent catalog synchronized cleanly.");
      await loadData();
    } catch (err) {
      toast("danger", formatApiError(err, "Failed to bootstrap canonical catalog."));
    } finally {
      setBootstrapping(false);
    }
  };

  const handleModeChange = async (swarmKey: string, mode: "ACTIVE" | "STANDBY" | "ISOLATED") => {
    setUpdatingKey(swarmKey);
    try {
      await platformApi.updateSwarmMode(swarmKey, mode);
      toast("success", `${swarmKey} switched to ${mode}.`);
      await loadData();
    } catch (err) {
      toast("danger", formatApiError(err, "Failed to update swarm execution mode."));
    } finally {
      setUpdatingKey(null);
    }
  };

  return (
    <div className="space-y-6 pt-2">
      <Rise>
        <PageHeader
          title="Agent & Swarm Registry"
          sub="Reusable specialist RAIC capabilities composed into 6 domain swarms without agent duplication."
          icon={Cpu}
          tone="tactical"
          actions={
            <div className="flex items-center gap-2">
              <Button variant="secondary" size="sm" onClick={loadData} loading={loading}>
                <RefreshCw className="w-4 h-4 mr-1" />
                Refresh
              </Button>
              <Button variant="primary" size="sm" onClick={handleBootstrap} loading={bootstrapping}>
                <Sparkles className="w-4 h-4 mr-1" />
                Bootstrap Canonical Catalog
              </Button>
            </div>
          }
        />
      </Rise>

      {/* Specialist Swarms Grid */}
      <Rise index={1}>
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-ink flex items-center gap-2">
              <Layers className="w-4 h-4 text-accent" />
              Specialist Swarms ({swarms.length})
            </h2>
            <span className="text-xs text-ink-3 font-mono">ACTIVE / STANDBY / ISOLATED</span>
          </div>

          {swarms.length === 0 && !loading ? (
            <Card className="p-8 text-center text-sm text-ink-3 space-y-3">
              <p>No swarms registered yet in PostgreSQL.</p>
              <Button variant="primary" size="sm" onClick={handleBootstrap} loading={bootstrapping}>
                Bootstrap 6 Swarms & 12 Agents
              </Button>
            </Card>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {swarms.map((swarm) => (
                <Card key={swarm.swarm_key}>
                  <CardHeader
                    title={swarm.name}
                    sub={<span className="font-mono">{swarm.swarm_key} • {swarm.category} • v{swarm.current_version}</span>}
                    action={
                      <Badge tone={swarm.health_status === "HEALTHY" ? "success" : swarm.health_status === "DEGRADED" ? "warning" : "danger"}>
                        <ShieldCheck className="w-3 h-3 mr-1" />
                        {swarm.health_status}
                      </Badge>
                    }
                  />
                  <div className="px-5 py-4 space-y-3 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-ink-3">Execution Mode: <strong className="font-mono text-ink">{swarm.execution_mode}</strong></span>
                      <Badge tone={swarm.priority === "CRITICAL" ? "critical" : "info"}>{swarm.priority}</Badge>
                    </div>

                    <div className="flex flex-wrap gap-1.5">
                      {swarm.member_agents.map((m) => (
                        <span
                          key={`${swarm.swarm_key}-${m.agent_key}`}
                          className="px-2 py-0.5 rounded-pill border border-line bg-surface-2 font-mono text-[11px] text-ink-2"
                        >
                          {m.agent_key} ({m.role_in_swarm})
                        </span>
                      ))}
                    </div>

                    <div className="flex items-center gap-2 pt-2 border-t border-line">
                      {(["ACTIVE", "STANDBY", "ISOLATED"] as const).map((mode) => (
                        <Button
                          key={mode}
                          size="sm"
                          variant={swarm.execution_mode === mode ? (mode === "ISOLATED" ? "danger" : "primary") : "secondary"}
                          disabled={updatingKey === swarm.swarm_key}
                          onClick={() => handleModeChange(swarm.swarm_key, mode)}
                        >
                          {mode}
                        </Button>
                      ))}
                    </div>
                  </div>
                </Card>
              ))}
            </div>
          )}
        </div>
      </Rise>

      {/* Reusable Agent Catalog */}
      <Rise index={2}>
        <Card>
          <CardHeader
            title={`Registered Reusable Agents (${agents.length})`}
            sub="Single source of truth for agent capabilities, permissions, latency SLA, and health"
          />
          <div className="p-5 grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
            {agents.map((ag) => (
              <Inset key={ag.agent_key} className="space-y-2 text-xs">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="font-semibold text-ink">{ag.display_name}</div>
                    <div className="font-mono text-[11px] text-ink-3">{ag.agent_key} • v{ag.current_version}</div>
                  </div>
                  <Badge tone={ag.health_status === "HEALTHY" && ag.availability ? "success" : "warning"}>
                    {ag.health_status}
                  </Badge>
                </div>
                <div className="flex flex-wrap gap-1">
                  {ag.required_permissions.map((perm) => (
                    <span key={perm} className="px-1.5 py-0.5 rounded bg-surface border border-line font-mono text-[10px] text-ink-3">
                      {perm}
                    </span>
                  ))}
                </div>
              </Inset>
            ))}
          </div>
        </Card>
      </Rise>
    </div>
  );
}

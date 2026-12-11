"use client";

import { useEffect, useState } from "react";
import { Radar, RefreshCw, ShieldAlert, KeyRound, Plus, Search, Lock } from "lucide-react";

import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader, Inset } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Rise } from "@/components/ui/motion";
import { useToast } from "@/components/ui/toast";
import { platformApi } from "@/services/platformApi";
import { formatApiError } from "@/lib/api";
import type {
  DeceptionEnvironment,
  DeceptionIncident,
  DeceptionInteraction,
  DeceptionResource,
  ThreatIndicator,
} from "@/types/platform";

export default function DeceptionEnginePage() {
  const toast = useToast();
  const [tab, setTab] = useState<"environments" | "incidents" | "interactions" | "indicators">("incidents");
  const [environments, setEnvironments] = useState<DeceptionEnvironment[]>([]);
  const [resources, setResources] = useState<DeceptionResource[]>([]);
  const [interactions, setInteractions] = useState<DeceptionInteraction[]>([]);
  const [incidents, setIncidents] = useState<DeceptionIncident[]>([]);
  const [indicators, setIndicators] = useState<ThreatIndicator[]>([]);
  const [distinctionLabel, setDistinctionLabel] = useState<string>("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  // New Canary Form
  const [resourceKey, setResourceKey] = useState("");
  const [resourceType, setResourceType] = useState("CANARY_DOCUMENT");
  const [routeOrId, setRouteOrId] = useState("");
  const [candidateToken, setCandidateToken] = useState("");

  const loadAll = async () => {
    try {
      setLoading(true);
      const [envs, resList, incList, interList, indRes] = await Promise.all([
        platformApi.listDeceptionEnvironments(),
        platformApi.listDeceptionResources(),
        platformApi.listDeceptionIncidents(),
        platformApi.listDeceptionInteractions(),
        platformApi.listDeceptionIndicators(false),
      ]);
      setEnvironments(envs || []);
      setResources(resList || []);
      setIncidents(incList || []);
      setInteractions(interList || []);
      setIndicators(indRes?.indicators || []);
      setDistinctionLabel(indRes?.intelligence_distinction || "");
    } catch (err) {
      toast("danger", formatApiError(err, "Failed to load DR-DAE deception telemetry."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [envs, resList, incList, interList, indRes] = await Promise.all([
          platformApi.listDeceptionEnvironments(),
          platformApi.listDeceptionResources(),
          platformApi.listDeceptionIncidents(),
          platformApi.listDeceptionInteractions(),
          platformApi.listDeceptionIndicators(false),
        ]);
        if (!active) return;
        setEnvironments(envs || []);
        setResources(resList || []);
        setIncidents(incList || []);
        setInteractions(interList || []);
        setIndicators(indRes?.indicators || []);
        setDistinctionLabel(indRes?.intelligence_distinction || "");
      } catch (err) {
        if (active) toast("danger", formatApiError(err, "Failed to load DR-DAE deception telemetry."));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [toast]);

  const handleResetEnv = async (envKey: string) => {
    setBusy(true);
    try {
      await platformApi.resetDeceptionEnvironment(envKey);
      toast("success", `Decoy environment ${envKey} reset and canary hashes rotated.`);
      await loadAll();
    } catch (err) {
      toast("danger", formatApiError(err, "Failed to reset decoy environment."));
    } finally {
      setBusy(false);
    }
  };

  const handleCreateCanary = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!resourceKey.trim() || !routeOrId.trim()) return;
    setBusy(true);
    try {
      const created = await platformApi.createCanaryResource({
        resource_key: resourceKey.trim(),
        resource_type: resourceType,
        route_or_identifier: routeOrId.trim(),
      });
      toast("success", `Canary minted (prefix: ${String(created.canary_token_prefix || created.canary_token || "ready")}).`);
      setResourceKey("");
      setRouteOrId("");
      await loadAll();
    } catch (err) {
      toast("danger", formatApiError(err, "Failed to mint canary resource."));
    } finally {
      setBusy(false);
    }
  };

  const handleCanaryCheck = async () => {
    if (!candidateToken.trim()) return;
    setBusy(true);
    try {
      const res = await platformApi.checkCanaryToken(candidateToken.trim());
      if (res.matched) {
        toast("warning", `Canary MATCHED (${String(res.resource_key)}). Incident ${String(res.incident_code)} opened.`);
      } else {
        toast("info", "Candidate token did not match any active DR-DAE canary.");
      }
      setCandidateToken("");
      await loadAll();
    } catch (err) {
      toast("danger", formatApiError(err, "Canary sensor verification failed."));
    } finally {
      setBusy(false);
    }
  };

  const handleIncidentStatus = async (incidentId: string, status: string) => {
    setBusy(true);
    try {
      await platformApi.updateDeceptionIncidentStatus(incidentId, status, "Updated via DR-DAE Console");
      toast("success", `Incident transitioned to ${status}.`);
      await loadAll();
    } catch (err) {
      toast("danger", formatApiError(err, "Failed to update incident status."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6 pt-2">
      <Rise>
        <PageHeader
          title="DR-DAE Defensive Deception"
          sub="Strictly isolated synthetic decoys, canary tripwires, hash-chained interaction telemetry, and adversary indicators."
          icon={Radar}
          tone="danger"
          badge={{ label: "Deny-All Outbound", tone: "warning" }}
          actions={
            <Button variant="secondary" size="sm" onClick={loadAll} loading={loading}>
              <RefreshCw className="w-4 h-4 mr-1" />
              Refresh
            </Button>
          }
        />
      </Rise>

      <div className="flex flex-wrap gap-2 border-b border-line pb-3">
        {(
          [
            ["incidents", `Deception Incidents (${incidents.length})`],
            ["environments", `Environments & Canaries (${resources.length})`],
            ["interactions", `Telemetry Stream (${interactions.length})`],
            ["indicators", `CTI Indicators (${indicators.length})`],
          ] as const
        ).map(([key, label]) => (
          <Button
            key={key}
            size="sm"
            variant={tab === key ? "primary" : "secondary"}
            onClick={() => setTab(key)}
          >
            {label}
          </Button>
        ))}
      </div>

      {tab === "incidents" && (
        <div className="space-y-3">
          {incidents.length === 0 ? (
            <Card className="p-8 text-center text-sm text-ink-3">No hostile decoy incidents recorded yet.</Card>
          ) : (
            incidents.map((inc) => (
              <Card key={inc.id}>
                <CardHeader
                  title={`${inc.incident_code} • ${inc.threat_category}`}
                  sub={`Session: ${inc.attacker_session_id} • Confidence: ${(inc.confidence_score * 100).toFixed(0)}%`}
                  action={
                    <div className="flex items-center gap-2">
                      <Badge tone={inc.severity === "CRITICAL" || inc.severity === "HIGH" ? "danger" : "warning"}>
                        {inc.severity}
                      </Badge>
                      <Badge tone="accent">{inc.status}</Badge>
                    </div>
                  }
                />
                <div className="px-5 py-4 space-y-3 text-xs">
                  <p className="text-ink-2 whitespace-pre-line">{inc.analysis_summary}</p>
                  {inc.behavior_tags.length > 0 && (
                    <div className="flex flex-wrap gap-1.5">
                      {inc.behavior_tags.map((tag) => (
                        <span key={tag} className="px-2 py-0.5 rounded-pill border border-line bg-surface-2 font-mono text-[10px]">
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}
                  <div className="flex flex-wrap gap-2 pt-2 border-t border-line">
                    {(["ANALYZED", "CONTAINED", "ESCALATED", "RESOLVED"] as const).map((st) => (
                      <Button
                        key={st}
                        size="sm"
                        variant={inc.status === st ? "primary" : "secondary"}
                        disabled={busy}
                        onClick={() => handleIncidentStatus(inc.id, st)}
                      >
                        {st}
                      </Button>
                    ))}
                  </div>
                </div>
              </Card>
            ))
          )}
        </div>
      )}

      {tab === "environments" && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {environments.map((env) => (
              <Card key={env.id}>
                <CardHeader
                  title={env.name}
                  sub={<span className="font-mono">{env.env_key} • {env.boundary_mode}</span>}
                  action={<Badge tone="success">{env.status}</Badge>}
                />
                <div className="px-5 py-4 space-y-3 text-xs">
                  <div className="grid grid-cols-2 gap-2">
                    <Inset className="p-2.5">
                      <div className="text-ink-3 text-[10px] uppercase">Outbound Policy</div>
                      <div className="font-mono font-bold text-ink mt-0.5 flex items-center gap-1">
                        <Lock className="w-3 h-3 text-amber-400" />
                        {env.outbound_network_policy}
                      </div>
                    </Inset>
                    <Inset className="p-2.5">
                      <div className="text-ink-3 text-[10px] uppercase">Rate Limit</div>
                      <div className="font-mono font-bold text-ink mt-0.5">{env.max_requests_per_minute} req/min</div>
                    </Inset>
                  </div>
                  <Button size="sm" variant="danger" disabled={busy} onClick={() => handleResetEnv(env.env_key)}>
                    Reset Environment & Rotate Canaries
                  </Button>
                </div>
              </Card>
            ))}
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card>
              <CardHeader title="Mint Canary Resource" sub="Generates hashed decoy credential, endpoint, or document trap" />
              <form onSubmit={handleCreateCanary} className="p-5 space-y-3 text-xs">
                <input
                  type="text"
                  value={resourceKey}
                  onChange={(e) => setResourceKey(e.target.value)}
                  placeholder="Resource key (e.g., canary_upi_dump_01)"
                  className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink"
                />
                <select
                  value={resourceType}
                  onChange={(e) => setResourceType(e.target.value)}
                  className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink"
                >
                  <option value="CANARY_DOCUMENT">CANARY_DOCUMENT</option>
                  <option value="NON_PROD_CREDENTIAL">NON_PROD_CREDENTIAL</option>
                  <option value="DECOY_API_ENDPOINT">DECOY_API_ENDPOINT</option>
                  <option value="DECOY_AUTH_SERVICE">DECOY_AUTH_SERVICE</option>
                  <option value="SYNTHETIC_CASE_RECORD">SYNTHETIC_CASE_RECORD</option>
                </select>
                <input
                  type="text"
                  value={routeOrId}
                  onChange={(e) => setRouteOrId(e.target.value)}
                  placeholder="Route or identifier (e.g., /decoy/api/evidence/export)"
                  className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink"
                />
                <Button type="submit" variant="primary" size="sm" disabled={busy}>
                  <Plus className="w-3.5 h-3.5 mr-1" />
                  Create Canary Trap
                </Button>
              </form>
            </Card>

            <Card>
              <CardHeader title="Canary Token Exposure Sensor" sub="Verify suspected external token against hashed DR-DAE tripwires" />
              <div className="p-5 space-y-3 text-xs">
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={candidateToken}
                    onChange={(e) => setCandidateToken(e.target.value)}
                    placeholder="dr_canary_..."
                    className="flex-1 h-9 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
                  />
                  <Button variant="primary" size="sm" disabled={busy || !candidateToken.trim()} onClick={handleCanaryCheck}>
                    <Search className="w-3.5 h-3.5 mr-1" />
                    Check
                  </Button>
                </div>
                <div className="space-y-1.5 pt-2 max-h-48 overflow-y-auto">
                  {resources.map((r) => (
                    <Inset key={r.id} className="p-2.5 flex items-center justify-between gap-2">
                      <div>
                        <div className="font-mono font-semibold text-ink">{r.resource_key}</div>
                        <div className="text-[11px] text-ink-3">{r.resource_type} • prefix {r.canary_token_prefix}</div>
                      </div>
                      <Badge tone={r.hit_count > 0 ? "danger" : "neutral"}>{r.hit_count} hits</Badge>
                    </Inset>
                  ))}
                </div>
              </div>
            </Card>
          </div>
        </div>
      )}

      {tab === "interactions" && (
        <Card>
          <CardHeader title="Immutable Interaction Collector" sub="Hash-chained telemetry captured by decoy gateways without executing payloads" />
          <div className="p-5 space-y-2.5 text-xs">
            {interactions.length === 0 ? (
              <div className="text-center py-8 text-ink-3">No decoy interactions captured yet.</div>
            ) : (
              interactions.map((row) => (
                <Inset key={row.id} className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div className="space-y-0.5">
                    <div className="font-mono font-semibold text-ink">
                      {row.http_method} {row.endpoint_path} {row.canary_triggered ? " [CANARY TRIGGERED]" : ""}
                    </div>
                    <div className="text-ink-3">
                      Session {row.session_identifier} • Seq #{row.sequence_number} • IP {row.network_indicator || "n/a"}
                    </div>
                  </div>
                  <div className="font-mono text-[10px] text-ink-3 truncate max-w-xs">
                    hash:{row.event_hash.slice(0, 16)}…
                  </div>
                </Inset>
              ))
            )}
          </div>
        </Card>
      )}

      {tab === "indicators" && (
        <Card>
          <CardHeader
            title="Threat Intelligence Indicators"
            sub={distinctionLabel || "UNVERIFIED_TELEMETRY_UNLESS_CANARY_CONFIRMED"}
          />
          <div className="p-5 space-y-2.5 text-xs">
            {indicators.length === 0 ? (
              <div className="text-center py-8 text-ink-3">No extracted IOC indicators yet.</div>
            ) : (
              indicators.map((ind) => (
                <Inset key={ind.id} className="flex items-center justify-between gap-2">
                  <div>
                    <div className="font-mono font-semibold text-ink">{ind.indicator_type}: {ind.indicator_value}</div>
                    <div className="text-ink-3">
                      Classification: {ind.classification} • Hits: {ind.hit_count} • Confidence: {(ind.confidence_score * 100).toFixed(0)}%
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Badge tone={ind.is_active_block ? "danger" : "neutral"}>
                      <KeyRound className="w-3 h-3 mr-1" />
                      {ind.is_active_block ? "Active Block" : "Observed"}
                    </Badge>
                    {!ind.is_active_block && <ShieldAlert className="w-4 h-4 text-ink-3" />}
                  </div>
                </Inset>
              ))
            )}
          </div>
        </Card>
      )}
    </div>
  );
}

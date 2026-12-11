"use client";

import { useEffect, useState } from "react";
import { GitBranch, RefreshCw, Play, ShieldCheck, RotateCcw, Plus } from "lucide-react";

import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader, Inset } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Rise } from "@/components/ui/motion";
import { useToast } from "@/components/ui/toast";
import { platformApi } from "@/services/platformApi";
import { formatApiError } from "@/lib/api";
import type { AgentEvolutionReport, EvaluationDataset, RegisteredAgent } from "@/types/platform";

export default function AgentEvolutionPage() {
  const toast = useToast();
  const [agents, setAgents] = useState<RegisteredAgent[]>([]);
  const [datasets, setDatasets] = useState<EvaluationDataset[]>([]);
  const [selectedAgent, setSelectedAgent] = useState<string>("");
  const [selectedDataset, setSelectedDataset] = useState<string>("");
  const [report, setReport] = useState<AgentEvolutionReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  // Register Candidate Generation form
  const [candidateVersion, setCandidateVersion] = useState("2.0.0-rc1");
  const [generationNum, setGenerationNum] = useState(2);
  const [modelVer, setModelVer] = useState("2.0");
  const [changelog, setChangelog] = useState("Improved recall and grounding calibration");
  const [guardianApproved, setGuardianApproved] = useState(false);

  const loadEvolutionForAgent = async (agentKey: string) => {
    if (!agentKey) return;
    try {
      const evo = await platformApi.getAgentEvolution(agentKey);
      setReport(evo);
    } catch (err) {
      toast("danger", formatApiError(err, `Failed to load evolution lifecycle for ${agentKey}.`));
    }
  };

  const loadInitial = async () => {
    try {
      setLoading(true);
      const [aRes, dRes] = await Promise.all([
        platformApi.listAgents(),
        platformApi.getEvaluationDatasets(),
      ]);
      const list = aRes.agents || [];
      setAgents(list);
      setDatasets(dRes.datasets || []);
      if (dRes.datasets?.length && !selectedDataset) {
        setSelectedDataset(dRes.datasets[0].dataset_key);
      }
      if (list.length) {
        const key = selectedAgent || list[0].agent_key;
        setSelectedAgent(key);
        await loadEvolutionForAgent(key);
      }
    } catch (err) {
      toast("danger", formatApiError(err, "Unable to initialize Agent Evolution view."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [aRes, dRes] = await Promise.all([
          platformApi.listAgents(),
          platformApi.getEvaluationDatasets(),
        ]);
        if (!active) return;
        const list = aRes.agents || [];
        setAgents(list);
        setDatasets(dRes.datasets || []);
        if (dRes.datasets?.length) {
          setSelectedDataset(dRes.datasets[0].dataset_key);
        }
        if (list.length) {
          const key = list[0].agent_key;
          setSelectedAgent(key);
          const evo = await platformApi.getAgentEvolution(key);
          if (active) setReport(evo);
        }
      } catch (err) {
        if (active) toast("danger", formatApiError(err, "Unable to initialize Agent Evolution view."));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [toast]);

  const handleSelectAgent = async (key: string) => {
    setSelectedAgent(key);
    await loadEvolutionForAgent(key);
  };

  const handleRegisterCandidate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedAgent || !candidateVersion.trim()) return;
    setBusy(true);
    try {
      await platformApi.registerCandidateGeneration(selectedAgent, {
        version: candidateVersion.trim(),
        generation_number: generationNum,
        model_version: modelVer.trim(),
        changelog: changelog.trim(),
      });
      toast("success", `Candidate v${candidateVersion} registered for ${selectedAgent}.`);
      await loadEvolutionForAgent(selectedAgent);
    } catch (err) {
      toast("danger", formatApiError(err, "Candidate registration failed."));
    } finally {
      setBusy(false);
    }
  };

  const runStageAction = async (version: string, action: "evaluate" | "shadow" | "canary" | "promote") => {
    if (!selectedAgent) return;
    setBusy(true);
    try {
      if (action === "evaluate") {
        await platformApi.evaluateCandidateGeneration(selectedAgent, version, {
          dataset_key: selectedDataset || undefined,
          baseline_version: report?.active_production_version,
        });
        toast("success", `Offline evaluation finished for ${version}.`);
      } else if (action === "shadow") {
        await platformApi.runShadowExecution(selectedAgent, version, 100);
        toast("success", `Shadow execution completed for ${version}.`);
      } else if (action === "canary") {
        await platformApi.configureCanary(selectedAgent, version, 10);
        toast("success", `Canary rollout enabled (10% traffic) for ${version}.`);
      } else {
        await platformApi.promoteGeneration(selectedAgent, version, guardianApproved, "Approved via Admin Evolution Console");
        toast("success", `Generation ${version} promoted cleanly.`);
      }
      await loadEvolutionForAgent(selectedAgent);
    } catch (err) {
      toast("warning", formatApiError(err, `Evolution stage '${action}' rejected by gatekeeper.`));
    } finally {
      setBusy(false);
    }
  };

  const handleRollback = async (targetVersion?: string) => {
    if (!selectedAgent) return;
    setBusy(true);
    try {
      await platformApi.rollbackAgentGeneration(selectedAgent, "Admin initiated controlled rollback", targetVersion);
      toast("success", `Rolled back ${selectedAgent} cleanly.`);
      await loadEvolutionForAgent(selectedAgent);
    } catch (err) {
      toast("danger", formatApiError(err, "Rollback failed."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6 pt-2">
      <Rise>
        <PageHeader
          title="Agent Evolution Framework"
          sub="Controlled lifecycle: Register Candidate -> Offline Dataset Evaluation -> Shadow -> Canary -> Guardian-Gated Promotion & Rollback."
          icon={GitBranch}
          tone="tactical"
          actions={
            <Button variant="secondary" size="sm" onClick={loadInitial} loading={loading}>
              <RefreshCw className="w-4 h-4 mr-1" />
              Refresh
            </Button>
          }
        />
      </Rise>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card>
          <CardHeader title="Target Agent & Dataset" sub="Select registered specialist to inspect generations" />
          <div className="p-5 space-y-3 text-xs">
            <div>
              <label className="block text-ink-3 mb-1">Registered Agent</label>
              <select
                value={selectedAgent}
                onChange={(e) => handleSelectAgent(e.target.value)}
                className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
              >
                {agents.map((a) => (
                  <option key={a.agent_key} value={a.agent_key}>
                    {a.agent_key} (prod v{a.current_version})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-ink-3 mb-1">Evaluation Benchmark Dataset</label>
              <select
                value={selectedDataset}
                onChange={(e) => setSelectedDataset(e.target.value)}
                className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
              >
                {datasets.map((d) => (
                  <option key={d.dataset_key} value={d.dataset_key}>
                    {d.dataset_key} {d.case_count ? `(${d.case_count} cases)` : ""}
                  </option>
                ))}
              </select>
            </div>
            {report && (
              <Inset className="p-3 space-y-1">
                <div className="text-ink-3">Active Production Version</div>
                <div className="font-mono font-bold text-ink text-sm">
                  v{report.active_production_version} • {report.health_status}
                </div>
              </Inset>
            )}
          </div>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader title="Register New Generation Candidate" sub="New versions start unapproved in offline staging" />
          <form onSubmit={handleRegisterCandidate} className="p-5 grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
            <input
              type="text"
              value={candidateVersion}
              onChange={(e) => setCandidateVersion(e.target.value)}
              placeholder="Candidate version (e.g., 2.0.0-rc1)"
              className="h-9 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
            />
            <input
              type="number"
              min={1}
              max={100}
              value={generationNum}
              onChange={(e) => setGenerationNum(Number(e.target.value))}
              placeholder="Generation number"
              className="h-9 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
            />
            <input
              type="text"
              value={modelVer}
              onChange={(e) => setModelVer(e.target.value)}
              placeholder="Model identifier"
              className="h-9 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
            />
            <input
              type="text"
              value={changelog}
              onChange={(e) => setChangelog(e.target.value)}
              placeholder="Changelog summary"
              className="h-9 px-3 rounded-control border border-line bg-surface-2 text-ink"
            />
            <div className="sm:col-span-2 flex flex-wrap items-center justify-between gap-3 pt-1">
              <label className="inline-flex items-center gap-2 text-ink-2">
                <input
                  type="checkbox"
                  checked={guardianApproved}
                  onChange={(e) => setGuardianApproved(e.target.checked)}
                />
                Include Guardian release sign-off for promotion checks
              </label>
              <Button type="submit" variant="primary" size="sm" disabled={busy || !selectedAgent}>
                <Plus className="w-3.5 h-3.5 mr-1" />
                Register Generation Candidate
              </Button>
            </div>
          </form>
        </Card>
      </div>

      {/* Release Candidates */}
      <Card>
        <CardHeader
          title={`Release Candidates & Promotion Pipeline (${report?.releases.length || 0})`}
          sub="A higher version never promotes automatically without evaluation pass, shadow validation, and Guardian approval"
          action={
            <Button size="sm" variant="danger" disabled={busy || !selectedAgent} onClick={() => handleRollback()}>
              <RotateCcw className="w-3.5 h-3.5 mr-1" />
              Rollback Active Version
            </Button>
          }
        />
        <div className="p-5 space-y-3 text-xs">
          {!report || report.releases.length === 0 ? (
            <div className="text-center py-6 text-ink-3">No candidate generations registered for {selectedAgent || "this agent"} yet.</div>
          ) : (
            report.releases.map((rel) => (
              <Inset key={rel.release_id} className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="font-mono font-bold text-ink text-sm">v{rel.version}</span>
                    <span className="ml-2 text-ink-3">Gen {rel.generation_number} • Prev approved: {rel.previous_approved_version || "none"}</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Badge tone={rel.is_approved ? "success" : "warning"}>{rel.lifecycle_stage}</Badge>
                    {rel.shadow_enabled && <Badge tone="info">Shadow {rel.shadow_runs_count} runs ({(rel.shadow_agreement_rate * 100).toFixed(0)}%)</Badge>}
                    {rel.canary_traffic_percent > 0 && <Badge tone="peach">Canary {rel.canary_traffic_percent}%</Badge>}
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="secondary" disabled={busy} onClick={() => runStageAction(rel.version, "evaluate")}>
                    <Play className="w-3 h-3 mr-1" />
                    Evaluate
                  </Button>
                  <Button size="sm" variant="secondary" disabled={busy} onClick={() => runStageAction(rel.version, "shadow")}>
                    Run Shadow
                  </Button>
                  <Button size="sm" variant="secondary" disabled={busy} onClick={() => runStageAction(rel.version, "canary")}>
                    Canary 10%
                  </Button>
                  <Button size="sm" variant="primary" disabled={busy} onClick={() => runStageAction(rel.version, "promote")}>
                    <ShieldCheck className="w-3.5 h-3.5 mr-1" />
                    Promote
                  </Button>
                </div>
              </Inset>
            ))
          )}
        </div>
      </Card>

      {/* Evaluations History */}
      <Card>
        <CardHeader title={`Offline Benchmark Evaluations (${report?.evaluations.length || 0})`} sub="Regression & grounding comparison against baseline" />
        <div className="p-5 space-y-2.5 text-xs">
          {!report || report.evaluations.length === 0 ? (
            <div className="text-center py-6 text-ink-3">No offline evaluation runs recorded yet.</div>
          ) : (
            report.evaluations.map((ev) => (
              <Inset key={ev.evaluation_id} className="space-y-1.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-mono font-semibold text-ink">
                    v{ev.candidate_version} vs {ev.baseline_version || "baseline"} ({ev.dataset_key || "default"})
                  </div>
                  <Badge tone={ev.overall_passed ? "success" : "danger"}>
                    {ev.overall_passed ? "PASSED" : "BLOCKED"}
                  </Badge>
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-ink-2 font-mono text-[11px]">
                  <div>Acc: {(ev.accuracy * 100).toFixed(1)}%</div>
                  <div>Prec/Rec: {(ev.precision * 100).toFixed(0)}% / {(ev.recall * 100).toFixed(0)}%</div>
                  <div>FPR: {(ev.false_positive_rate * 100).toFixed(1)}%</div>
                  <div>Grounding: {(ev.evidence_grounding_score * 100).toFixed(0)}%</div>
                  <div>Robustness: {(ev.security_robustness_score * 100).toFixed(0)}%</div>
                </div>
                {ev.failure_reasons.length > 0 && (
                  <div className="text-danger text-[11px]">Blocking criteria: {ev.failure_reasons.join("; ")}</div>
                )}
              </Inset>
            ))
          )}
        </div>
      </Card>
    </div>
  );
}

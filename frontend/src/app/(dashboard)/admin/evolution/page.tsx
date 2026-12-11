"use client";

import { useEffect, useState } from "react";
import {
  GitBranch,
  RefreshCw,
  Play,
  ShieldCheck,
  RotateCcw,
  Plus,
  FlaskConical,
  EyeOff,
  Split,
  Rocket,
  CheckCircle2,
  AlertTriangle,
  Info,
} from "lucide-react";

import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader, Inset } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Rise } from "@/components/ui/motion";
import { useToast } from "@/components/ui/toast";
import { platformApi } from "@/services/platformApi";
import { formatApiError } from "@/lib/api";
import type { AgentEvolutionReport, EvaluationDataset, RegisteredAgent } from "@/types/platform";

const STAGE_META: Record<string, { label: string; tone: "neutral" | "info" | "warning" | "peach" | "success" | "danger"; hint: string }> = {
  DEVELOPMENT: {
    label: "Step 1: Draft (Not Live)",
    tone: "neutral",
    hint: "Saved safely in staging. Live users are not impacted.",
  },
  EVALUATED: {
    label: "Step 2: Accuracy Tested",
    tone: "info",
    hint: "Scored against historical practice fraud cases.",
  },
  SHADOW: {
    label: "Step 3: Silent Dry-Run",
    tone: "warning",
    hint: "Running silently alongside live traffic (logged only).",
  },
  CANARY: {
    label: "Step 4: Limited 10% Trial",
    tone: "peach",
    hint: "Handling 10% of cases to confirm real-world stability.",
  },
  PRODUCTION: {
    label: "Live (100% Users)",
    tone: "success",
    hint: "Approved and actively serving live platform investigations.",
  },
  ROLLED_BACK: {
    label: "Rolled Back (Undone)",
    tone: "danger",
    hint: "Reverted safely in favor of the prior approved version.",
  },
};

function getStageMeta(stage: string) {
  const key = (stage || "").toUpperCase();
  return (
    STAGE_META[key] || {
      label: key || "Draft",
      tone: "neutral" as const,
      hint: "Upgrade candidate in controlled review.",
    }
  );
}

const PIPELINE_STEPS = [
  {
    step: "1. Create Draft",
    sub: "Staging only",
    desc: "Save a new version without touching live users.",
    icon: Plus,
  },
  {
    step: "2. Accuracy Test",
    sub: "Practice cases",
    desc: "Verify accuracy & fewer false alarms vs. live AI.",
    icon: FlaskConical,
  },
  {
    step: "3. Silent Dry-Run",
    sub: "Shadow test",
    desc: "Compare answers quietly with zero user exposure.",
    icon: EyeOff,
  },
  {
    step: "4. 10% Trial & Live",
    sub: "Guardian sign-off",
    desc: "Test on 10% traffic, get approval, or Undo anytime.",
    icon: Rocket,
  },
];

export default function AgentEvolutionPage() {
  const toast = useToast();
  const [agents, setAgents] = useState<RegisteredAgent[]>([]);
  const [datasets, setDatasets] = useState<EvaluationDataset[]>([]);
  const [selectedAgent, setSelectedAgent] = useState<string>("");
  const [selectedDataset, setSelectedDataset] = useState<string>("");
  const [report, setReport] = useState<AgentEvolutionReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  // Prepare Draft Form State
  const [candidateVersion, setCandidateVersion] = useState("2.0.0-rc1");
  const [generationNum, setGenerationNum] = useState(2);
  const [modelVer, setModelVer] = useState("2.0");
  const [changelog, setChangelog] = useState("Improved fraud detection accuracy and evidence linking");
  const [guardianApproved, setGuardianApproved] = useState(false);

  const loadEvolutionForAgent = async (agentKey: string) => {
    if (!agentKey) return;
    try {
      const evo = await platformApi.getAgentEvolution(agentKey);
      setReport(evo);
    } catch (err) {
      toast("danger", formatApiError(err, `Failed to load upgrade history for ${agentKey}.`));
    }
  };

  const refreshAll = async () => {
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
      toast("danger", formatApiError(err, "Unable to load AI upgrade controls."));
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
        if (active) toast("danger", formatApiError(err, "Unable to initialize AI Upgrades console."));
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

  const handleRegisterDraft = async (e: React.FormEvent) => {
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
      toast("success", `Draft v${candidateVersion} saved safely (not live yet).`);
      await loadEvolutionForAgent(selectedAgent);
    } catch (err) {
      toast("danger", formatApiError(err, "Could not save draft version."));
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
        toast("success", `Accuracy test completed for v${version}. Check scorecard below.`);
      } else if (action === "shadow") {
        await platformApi.runShadowExecution(selectedAgent, version, 100);
        toast("success", `Silent dry-run completed for v${version} (users saw no changes).`);
      } else if (action === "canary") {
        await platformApi.configureCanary(selectedAgent, version, 10);
        toast("success", `Limited 10% rollout started for v${version}.`);
      } else {
        await platformApi.promoteGeneration(selectedAgent, version, guardianApproved, "Approved via Admin AI Upgrades Console");
        toast("success", `v${version} is now Live (100%).`);
      }
      await loadEvolutionForAgent(selectedAgent);
    } catch (err) {
      toast("warning", formatApiError(err, `Safety gate stopped '${action}'—check required test & approval steps.`));
    } finally {
      setBusy(false);
    }
  };

  const handleRollback = async (targetVersion?: string) => {
    if (!selectedAgent) return;
    setBusy(true);
    try {
      await platformApi.rollbackAgentGeneration(selectedAgent, "Admin clicked Undo to previous safe version", targetVersion);
      toast("success", `${selectedAgent} safely rolled back to previous approved version.`);
      await loadEvolutionForAgent(selectedAgent);
    } catch (err) {
      toast("danger", formatApiError(err, "Could not roll back to a prior version."));
    } finally {
      setBusy(false);
    }
  };

  const activeAgentObj = agents.find((a) => a.agent_key === selectedAgent);

  return (
    <div className="space-y-6 pt-2">
      <Rise>
        <PageHeader
          title="AI Agent Upgrades & Safety Testing"
          sub="Safely test improved AI versions on practice fraud cases before letting them handle live investigations—or undo cleanly anytime."
          icon={GitBranch}
          tone="tactical"
          actions={
            <Button variant="secondary" size="sm" onClick={refreshAll} loading={loading}>
              <RefreshCw className="w-4 h-4 mr-1" />
              Refresh
            </Button>
          }
        />
      </Rise>

      {/* 4-Step Visual Upgrade Pipeline */}
      <Rise index={1}>
        <Card>
          <CardHeader
            title="How Safe AI Upgrades Work (4 Steps)"
            sub="Higher version numbers never go live automatically—every upgrade must prove it beats the live AI safely."
          />
          <div className="p-5 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
            {PIPELINE_STEPS.map((item) => {
              const StepIcon = item.icon;
              return (
                <Inset key={item.step} className="p-3.5 space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-xs text-ink">{item.step}</span>
                    <StepIcon className="w-4 h-4 text-accent shrink-0" />
                  </div>
                  <div className="text-[11px] font-mono text-accent-text">{item.sub}</div>
                  <p className="text-xs text-ink-3 leading-relaxed">{item.desc}</p>
                </Inset>
              );
            })}
          </div>
        </Card>
      </Rise>

      {/* Choose Specialist + Create Draft */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card>
          <CardHeader
            title="1. Pick AI Specialist & Test Pack"
            sub="Choose which AI worker to inspect or upgrade"
          />
          <div className="p-5 space-y-4 text-xs">
            <div>
              <label htmlFor="select-agent" className="block font-semibold text-ink mb-1">
                AI Specialist to Upgrade
              </label>
              <select
                id="select-agent"
                value={selectedAgent}
                onChange={(e) => handleSelectAgent(e.target.value)}
                className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink"
              >
                {agents.map((a) => (
                  <option key={a.agent_key} value={a.agent_key}>
                    {a.display_name || a.agent_key} (Live v{a.current_version})
                  </option>
                ))}
              </select>
              {activeAgentObj && (
                <p className="mt-1 text-[11px] text-ink-3">ID: {activeAgentObj.agent_key}</p>
              )}
            </div>

            <div>
              <label htmlFor="select-dataset" className="block font-semibold text-ink mb-1">
                Practice Test Cases
              </label>
              <select
                id="select-dataset"
                value={selectedDataset}
                onChange={(e) => setSelectedDataset(e.target.value)}
                className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink"
              >
                {datasets.map((d) => (
                  <option key={d.dataset_key} value={d.dataset_key}>
                    {d.title || d.dataset_key} {d.case_count ? `(${d.case_count} cases)` : ""}
                  </option>
                ))}
              </select>
              <p className="mt-1 text-[11px] text-ink-3">
                Historical cases used to score accuracy before live release.
              </p>
            </div>

            {report && (
              <Inset className="p-3.5 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-ink-3 font-medium">Currently Live Version</span>
                  <Badge tone={report.health_status === "HEALTHY" ? "success" : "warning"}>
                    {report.health_status === "HEALTHY" ? "Healthy & Live" : report.health_status}
                  </Badge>
                </div>
                <div className="font-mono font-bold text-ink text-base">
                  v{report.active_production_version}
                </div>
              </Inset>
            )}
          </div>
        </Card>

        <Card className="lg:col-span-2">
          <CardHeader
            title="2. Prepare a New AI Version (Draft)"
            sub="Creates a safe test draft—does not change what citizens or officers see today"
          />
          <form onSubmit={handleRegisterDraft} className="p-5 grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs">
            <div>
              <label htmlFor="draft-version" className="block font-semibold text-ink mb-1">
                Version Tag
              </label>
              <input
                id="draft-version"
                type="text"
                value={candidateVersion}
                onChange={(e) => setCandidateVersion(e.target.value)}
                placeholder="e.g., 2.0.0-rc1"
                className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
              />
            </div>

            <div>
              <label htmlFor="draft-gen" className="block font-semibold text-ink mb-1">
                Upgrade Number
              </label>
              <input
                id="draft-gen"
                type="number"
                min={1}
                max={100}
                value={generationNum}
                onChange={(e) => setGenerationNum(Number(e.target.value))}
                className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
              />
            </div>

            <div>
              <label htmlFor="draft-model" className="block font-semibold text-ink mb-1">
                AI Model / Engine Name
              </label>
              <input
                id="draft-model"
                type="text"
                value={modelVer}
                onChange={(e) => setModelVer(e.target.value)}
                placeholder="e.g., 2.0"
                className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
              />
            </div>

            <div>
              <label htmlFor="draft-notes" className="block font-semibold text-ink mb-1">
                What Improved? (Release Notes)
              </label>
              <input
                id="draft-notes"
                type="text"
                value={changelog}
                onChange={(e) => setChangelog(e.target.value)}
                placeholder="Short summary of improvements"
                className="w-full h-9 px-3 rounded-control border border-line bg-surface-2 text-ink"
              />
            </div>

            <div className="sm:col-span-2 flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2 border-t border-line">
              <label className="inline-flex items-start sm:items-center gap-2 text-ink-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={guardianApproved}
                  onChange={(e) => setGuardianApproved(e.target.checked)}
                  className="mt-0.5 sm:mt-0"
                />
                <span>
                  <strong className="text-ink">Confirm Guardian Safety Review Completed</strong>
                  <span className="block sm:inline sm:ml-1.5 text-[11px] text-ink-3">
                    (Required before making an upgrade 100% live)
                  </span>
                </span>
              </label>
              <Button type="submit" variant="primary" size="sm" disabled={busy || !selectedAgent}>
                <Plus className="w-3.5 h-3.5 mr-1" />
                Save Draft Version
              </Button>
            </div>
          </form>
        </Card>
      </div>

      {/* Draft & Candidate Versions Pipeline */}
      <Card>
        <CardHeader
          title={`3. Upgrade Drafts & Rollout Controls (${report?.releases.length || 0})`}
          sub="Run checks left-to-right on a draft before clicking Make Live (100%)"
          action={
            <Button size="sm" variant="danger" disabled={busy || !selectedAgent} onClick={() => handleRollback()}>
              <RotateCcw className="w-3.5 h-3.5 mr-1" />
              Undo to Previous Safe Version
            </Button>
          }
        />
        <div className="p-5 space-y-3 text-xs">
          {!report || report.releases.length === 0 ? (
            <div className="text-center py-8 text-ink-3">
              No upgrade drafts saved for <strong>{activeAgentObj?.display_name || selectedAgent || "this specialist"}</strong> yet. Create one above to test safely.
            </div>
          ) : (
            report.releases.map((rel) => {
              const stageInfo = getStageMeta(rel.lifecycle_stage);
              return (
                <Inset key={rel.release_id} className="space-y-3">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="space-y-0.5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-mono font-bold text-ink text-sm">v{rel.version}</span>
                        <span className="text-ink-3">
                          Upgrade #{rel.generation_number} • Backup version: {rel.previous_approved_version ? `v${rel.previous_approved_version}` : "none"}
                        </span>
                      </div>
                      <p className="text-[11px] text-ink-3">{stageInfo.hint}</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge tone={stageInfo.tone}>{stageInfo.label}</Badge>
                      {rel.shadow_enabled && (
                        <Badge tone="info">
                          Dry-Run: {rel.shadow_runs_count} checks ({(rel.shadow_agreement_rate * 100).toFixed(0)}% match)
                        </Badge>
                      )}
                      {rel.canary_traffic_percent > 0 && (
                        <Badge tone="peach">{rel.canary_traffic_percent}% Live Trial</Badge>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={busy}
                      title="Grades accuracy and safety against practice fraud cases"
                      onClick={() => runStageAction(rel.version, "evaluate")}
                    >
                      <Play className="w-3 h-3 mr-1" />
                      1. Run Accuracy Test
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={busy}
                      title="Tests silently in background; results are logged only and hidden from users"
                      onClick={() => runStageAction(rel.version, "shadow")}
                    >
                      <EyeOff className="w-3 h-3 mr-1" />
                      2. Silent Dry-Run
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      disabled={busy}
                      title="Safely serves 10% of real investigations before full rollout"
                      onClick={() => runStageAction(rel.version, "canary")}
                    >
                      <Split className="w-3 h-3 mr-1" />
                      3. Try on 10% Cases
                    </Button>
                    <Button
                      size="sm"
                      variant="primary"
                      disabled={busy}
                      title="Makes this version the live default (requires test pass + Guardian check)"
                      onClick={() => runStageAction(rel.version, "promote")}
                    >
                      <ShieldCheck className="w-3.5 h-3.5 mr-1" />
                      4. Make Live (100%)
                    </Button>
                  </div>
                </Inset>
              );
            })
          )}
        </div>
      </Card>

      {/* Safety & Accuracy Test Results */}
      <Card>
        <CardHeader
          title={`4. Accuracy & Safety Test Scorecards (${report?.evaluations.length || 0})`}
          sub="Every draft must pass accuracy, low false-alarm, evidence-backing, and scam-resistance thresholds"
        />
        <div className="p-5 space-y-3 text-xs">
          {!report || report.evaluations.length === 0 ? (
            <div className="text-center py-8 text-ink-3">
              No practice test runs recorded yet. Click <strong>1. Run Accuracy Test</strong> on any draft above.
            </div>
          ) : (
            report.evaluations.map((ev) => (
              <Inset key={ev.evaluation_id} className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-semibold text-ink">
                    <span className="font-mono">v{ev.candidate_version}</span> compared against{" "}
                    <span className="font-mono">{ev.baseline_version ? `v${ev.baseline_version}` : "live AI"}</span>{" "}
                    <span className="text-ink-3 font-normal">({ev.dataset_key || "default test pack"})</span>
                  </div>
                  <Badge tone={ev.overall_passed ? "success" : "danger"}>
                    {ev.overall_passed ? (
                      <>
                        <CheckCircle2 className="w-3 h-3 mr-1" />
                        Ready for Next Step
                      </>
                    ) : (
                      <>
                        <AlertTriangle className="w-3 h-3 mr-1" />
                        Blocked by Safety Checks
                      </>
                    )}
                  </Badge>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
                  <div className="p-2 rounded-control bg-surface border border-line">
                    <div className="text-[10px] text-ink-3">Overall Accuracy</div>
                    <div className="font-mono font-bold text-ink text-sm">{(ev.accuracy * 100).toFixed(1)}%</div>
                  </div>
                  <div className="p-2 rounded-control bg-surface border border-line">
                    <div className="text-[10px] text-ink-3">Precision / Catch Rate</div>
                    <div className="font-mono font-bold text-ink text-sm">
                      {(ev.precision * 100).toFixed(0)}% / {(ev.recall * 100).toFixed(0)}%
                    </div>
                  </div>
                  <div className="p-2 rounded-control bg-surface border border-line">
                    <div className="text-[10px] text-ink-3">False Alarms (Lower Better)</div>
                    <div className="font-mono font-bold text-ink text-sm">{(ev.false_positive_rate * 100).toFixed(1)}%</div>
                  </div>
                  <div className="p-2 rounded-control bg-surface border border-line">
                    <div className="text-[10px] text-ink-3">Proof-Backed Answers</div>
                    <div className="font-mono font-bold text-ink text-sm">{(ev.evidence_grounding_score * 100).toFixed(0)}%</div>
                  </div>
                  <div className="p-2 rounded-control bg-surface border border-line">
                    <div className="text-[10px] text-ink-3">Attack Resistance</div>
                    <div className="font-mono font-bold text-ink text-sm">{(ev.security_robustness_score * 100).toFixed(0)}%</div>
                  </div>
                  <div className="p-2 rounded-control bg-surface border border-line">
                    <div className="text-[10px] text-ink-3">Change vs. Live AI</div>
                    <div className="font-mono font-bold text-ink text-sm">
                      {ev.regression_delta >= 0 ? "+" : ""}
                      {(ev.regression_delta * 100).toFixed(1)}%
                    </div>
                  </div>
                </div>

                {ev.failure_reasons.length > 0 && (
                  <div className="p-2.5 rounded-control border border-danger/30 bg-danger/10 text-danger text-[11px]">
                    <strong>Why upgrade is blocked:</strong> {ev.failure_reasons.join("; ")}
                  </div>
                )}
              </Inset>
            ))
          )}
        </div>
      </Card>

      {/* Plain-English Glossary */}
      <Card>
        <CardHeader
          title="Quick Terms Guide"
          sub="Plain-English meanings for AI upgrade & safety terms used on this page"
        />
        <div className="p-5 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
          <Inset className="space-y-1">
            <div className="font-semibold text-ink flex items-center gap-1.5">
              <Info className="w-3.5 h-3.5 text-accent" />
              Silent Dry-Run (Shadow)
            </div>
            <p className="text-ink-3 leading-relaxed">
              Runs the new AI quietly in the background on live cases to compare quality without showing unapproved results.
            </p>
          </Inset>
          <Inset className="space-y-1">
            <div className="font-semibold text-ink flex items-center gap-1.5">
              <Info className="w-3.5 h-3.5 text-accent" />
              10% Trial (Canary)
            </div>
            <p className="text-ink-3 leading-relaxed">
              Lets only 1 in 10 investigations try the upgraded AI first so any issue stays small and contained.
            </p>
          </Inset>
          <Inset className="space-y-1">
            <div className="font-semibold text-ink flex items-center gap-1.5">
              <Info className="w-3.5 h-3.5 text-accent" />
              Proof-Backed (Grounding)
            </div>
            <p className="text-ink-3 leading-relaxed">
              Checks how reliably the AI cites verified evidence rather than making unsupported guesses.
            </p>
          </Inset>
          <Inset className="space-y-1">
            <div className="font-semibold text-ink flex items-center gap-1.5">
              <Info className="w-3.5 h-3.5 text-accent" />
              Undo (Rollback)
            </div>
            <p className="text-ink-3 leading-relaxed">
              Instantly switches back to the last approved live version if accuracy drops or an unexpected bug appears.
            </p>
          </Inset>
        </div>
      </Card>
    </div>
  );
}

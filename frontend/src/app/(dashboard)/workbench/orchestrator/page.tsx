"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import axios from "axios";
import { Cpu, Play, RefreshCw, ShieldCheck, AlertTriangle, CheckCircle2, FileSearch } from "lucide-react";

import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader, Inset } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Rise } from "@/components/ui/motion";
import { useToast } from "@/components/ui/toast";
import { api, formatApiError } from "@/lib/api";
import { platformApi } from "@/services/platformApi";
import type {
  DRIOInvestigationListItem,
  DRIOPlanDetail,
  DRIOReportEnvelope,
  DRIOTaskItem,
} from "@/types/platform";

interface CaseOption {
  id: string;
  case_number: string;
  scam_type_code?: string;
  status: string;
}

function OrchestratorWorkspaceInner() {
  const toast = useToast();
  const searchParams = useSearchParams();
  const initialCaseId = searchParams.get("caseId") || "";

  const [cases, setCases] = useState<CaseOption[]>([]);
  const [selectedCaseId, setSelectedCaseId] = useState<string>(initialCaseId);
  const [costTier, setCostTier] = useState<"LOW" | "MEDIUM" | "HIGH">("HIGH");
  const [investigations, setInvestigations] = useState<DRIOInvestigationListItem[]>([]);
  const [activePlan, setActivePlan] = useState<DRIOPlanDetail | null>(null);
  const [tasks, setTasks] = useState<DRIOTaskItem[]>([]);
  const [report, setReport] = useState<DRIOReportEnvelope | null>(null);
  const [reviewNotes, setReviewNotes] = useState("");
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);

  const inspectPlan = async (planId: string) => {
    try {
      const [planRes, tasksRes, reportRes] = await Promise.all([
        platformApi.getInvestigationPlan(planId),
        platformApi.getInvestigationTasks(planId),
        platformApi.getInvestigationReport(planId).catch(() => null),
      ]);
      setActivePlan(planRes);
      setTasks(tasksRes.tasks || []);
      setReport(reportRes);
    } catch (err) {
      toast("danger", formatApiError(err, "Failed to inspect investigation plan."));
    }
  };

  const loadWorkspace = async () => {
    try {
      setLoading(true);
      const [casesRes, invRes] = await Promise.all([
        axios.get(api("/cases/?limit=30")).catch(() => ({ data: [] })),
        platformApi.listInvestigations().catch(() => ({ total: 0, investigations: [] })),
      ]);
      const rawCases = Array.isArray(casesRes.data) ? casesRes.data : (casesRes.data?.items || casesRes.data?.cases || []);
      setCases(rawCases);
      if (!selectedCaseId && rawCases.length) {
        setSelectedCaseId(initialCaseId || rawCases[0].id);
      }
      const list = invRes.investigations || [];
      setInvestigations(list);
      if (list.length) {
        await inspectPlan(list[0].plan_id);
      }
    } catch (err) {
      toast("danger", formatApiError(err, "Failed to load DR-IO Orchestrator workspace."));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [casesRes, invRes] = await Promise.all([
          axios.get(api("/cases/?limit=30")).catch(() => ({ data: [] })),
          platformApi.listInvestigations().catch(() => ({ total: 0, investigations: [] })),
        ]);
        if (!active) return;
        const rawCases = Array.isArray(casesRes.data) ? casesRes.data : (casesRes.data?.items || casesRes.data?.cases || []);
        setCases(rawCases);
        if (rawCases.length) {
          setSelectedCaseId((prev) => prev || initialCaseId || rawCases[0].id);
        }
        const list = invRes.investigations || [];
        setInvestigations(list);
        if (list.length) {
          const firstPlan = list[0].plan_id;
          const [planRes, tasksRes, reportRes] = await Promise.all([
            platformApi.getInvestigationPlan(firstPlan),
            platformApi.getInvestigationTasks(firstPlan),
            platformApi.getInvestigationReport(firstPlan).catch(() => null),
          ]);
          if (active) {
            setActivePlan(planRes);
            setTasks(tasksRes.tasks || []);
            setReport(reportRes);
          }
        }
      } catch (err) {
        if (active) toast("danger", formatApiError(err, "Failed to load DR-IO Orchestrator workspace."));
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [initialCaseId, toast]);

  const handleStartInvestigation = async () => {
    if (!selectedCaseId) {
      toast("warning", "Select a case docket first.");
      return;
    }
    setRunning(true);
    try {
      const started = await platformApi.startInvestigation({
        case_id: selectedCaseId,
        max_cost_tier: costTier,
        execute_immediately: true,
      });
      toast("success", `DR-IO completed plan (${started.task_count} tasks executed).`);
      await loadWorkspace();
      await inspectPlan(started.plan_id);
    } catch (err) {
      toast("danger", formatApiError(err, "DR-IO orchestration failed."));
    } finally {
      setRunning(false);
    }
  };

  const handleHumanReview = async (status: "APPROVED" | "NEEDS_MORE_INFO" | "REJECTED" | "ESCALATED") => {
    if (!activePlan) return;
    setRunning(true);
    try {
      await platformApi.reviewInvestigation(activePlan.plan_id, status, reviewNotes || undefined);
      toast("success", `Investigation report marked ${status}.`);
      await inspectPlan(activePlan.plan_id);
    } catch (err) {
      toast("danger", formatApiError(err, "Failed to record human investigator review."));
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-6 pt-2">
      <Rise>
        <PageHeader
          title="DR-IO Investigative Orchestrator"
          sub="Dynamic agent selection, deterministic policy validation, parallel task execution, and epistemically separated investigation reports."
          icon={Cpu}
          tone="tactical"
          actions={
            <Button variant="secondary" size="sm" onClick={loadWorkspace} loading={loading}>
              <RefreshCw className="w-4 h-4 mr-1" />
              Refresh
            </Button>
          }
        />
      </Rise>

      {/* Trigger New Orchestration */}
      <Card>
        <CardHeader title="Initiate Multi-Swarm Investigation Plan" sub="Select an authorized case docket and cost ceiling" />
        <div className="p-5 flex flex-col md:flex-row gap-3 items-stretch md:items-center text-xs">
          <select
            value={selectedCaseId}
            onChange={(e) => setSelectedCaseId(e.target.value)}
            className="flex-1 h-10 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
          >
            {cases.length === 0 ? (
              <option value="">No authorized cases found</option>
            ) : (
              cases.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.case_number} — {c.scam_type_code || "GENERAL"} ({c.status})
                </option>
              ))
            )}
          </select>
          <select
            value={costTier}
            onChange={(e) => setCostTier(e.target.value as "LOW" | "MEDIUM" | "HIGH")}
            className="h-10 px-3 rounded-control border border-line bg-surface-2 text-ink font-mono"
          >
            <option value="LOW">Cost Ceiling: LOW</option>
            <option value="MEDIUM">Cost Ceiling: MEDIUM</option>
            <option value="HIGH">Cost Ceiling: HIGH</option>
          </select>
          <Button variant="primary" disabled={running || !selectedCaseId} onClick={handleStartInvestigation}>
            <Play className="w-4 h-4 mr-1.5" />
            {running ? "Orchestrating…" : "Run DR-IO Investigation"}
          </Button>
        </div>
      </Card>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* Saved Investigation Plans */}
        <Card className="lg:col-span-1">
          <CardHeader title={`Investigation Plans (${investigations.length})`} sub="Click any plan to inspect tasks & report" />
          <div className="p-4 space-y-2 max-h-[540px] overflow-y-auto text-xs">
            {investigations.length === 0 ? (
              <div className="py-8 text-center text-ink-3">No DR-IO investigation runs recorded yet.</div>
            ) : (
              investigations.map((inv) => (
                <button
                  key={inv.plan_id}
                  type="button"
                  onClick={() => inspectPlan(inv.plan_id)}
                  className={`w-full text-left p-3 rounded-control border transition-colors ${
                    activePlan?.plan_id === inv.plan_id
                      ? "border-accent bg-accent/10"
                      : "border-line bg-surface-2 hover:bg-surface-3"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-bold text-ink">{inv.case_number || inv.case_id.slice(0, 8)}</span>
                    <Badge tone={inv.policy_validation_status === "APPROVED" ? "success" : "warning"}>
                      {inv.policy_validation_status}
                    </Badge>
                  </div>
                  <div className="text-ink-3 mt-1">
                    {inv.fraud_category} • {inv.selected_agents.length} agents • {inv.status}
                  </div>
                </button>
              ))
            )}
          </div>
        </Card>

        {/* Active Plan Detail & Epistemic Report */}
        <div className="lg:col-span-2 space-y-4">
          {!activePlan ? (
            <Card className="p-10 text-center text-sm text-ink-3">
              Run a DR-IO investigation or select an existing plan to inspect tasks and findings.
            </Card>
          ) : (
            <>
              <Card>
                <CardHeader
                  title={`Plan ${activePlan.correlation_id} (${activePlan.fraud_category})`}
                  sub={`Status: ${activePlan.status} • Policy: ${activePlan.policy_validation_status}`}
                  action={<Badge tone="accent">{tasks.length} Tasks</Badge>}
                />
                <div className="p-5 space-y-3 text-xs">
                  {activePlan.policy_violations?.length > 0 && (
                    <Inset className="p-3 border border-amber-500/30 bg-amber-500/10 text-amber-300">
                      Policy Notes: {activePlan.policy_violations.join("; ")}
                    </Inset>
                  )}

                  <div className="space-y-1.5">
                    <div className="font-semibold text-ink">Dispatched Idempotent Agent Tasks</div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                      {tasks.map((t) => (
                        <Inset key={t.task_id} className="p-2.5 flex items-center justify-between gap-2">
                          <div className="min-w-0">
                            <div className="font-mono font-semibold text-ink truncate">{t.task_type}</div>
                            <div className="text-[11px] text-ink-3 font-mono truncate">
                              v{t.agent_version} • key:{t.idempotency_key.slice(0, 12)}…
                            </div>
                          </div>
                          <Badge tone={t.status === "COMPLETED" ? "success" : "warning"}>{t.status}</Badge>
                        </Inset>
                      ))}
                    </div>
                  </div>
                </div>
              </Card>

              {report && (
                <Card>
                  <CardHeader
                    title="Consolidated Epistemic Report"
                    sub={report.summary}
                    action={
                      <Badge tone={report.human_review_status === "APPROVED" ? "success" : "peach"}>
                        <FileSearch className="w-3 h-3 mr-1" />
                        {report.human_review_status}
                      </Badge>
                    }
                  />
                  <div className="p-5 space-y-4 text-xs">
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                      <Inset className="space-y-1.5">
                        <div className="font-bold text-emerald-400 flex items-center gap-1">
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          Verified Evidence ({report.verified_findings?.length || 0})
                        </div>
                        {(report.verified_findings || []).map((f, i) => (
                          <div key={i} className="p-2 rounded bg-surface border border-line text-ink-2">
                            {f.statement}
                          </div>
                        ))}
                      </Inset>
                      <Inset className="space-y-1.5">
                        <div className="font-bold text-amber-400 flex items-center gap-1">
                          <ShieldCheck className="w-3.5 h-3.5" />
                          Analytical Inference ({report.analytical_inferences?.length || 0})
                        </div>
                        {(report.analytical_inferences || []).map((f, i) => (
                          <div key={i} className="p-2 rounded bg-surface border border-line text-ink-2">
                            {f.statement}
                          </div>
                        ))}
                      </Inset>
                      <Inset className="space-y-1.5">
                        <div className="font-bold text-ink-3 flex items-center gap-1">
                          <AlertTriangle className="w-3.5 h-3.5" />
                          Unverified Intelligence ({report.unverified_intelligence?.length || 0})
                        </div>
                        {(report.unverified_intelligence || []).map((f, i) => (
                          <div key={i} className="p-2 rounded bg-surface border border-line text-ink-3">
                            {f.statement}
                          </div>
                        ))}
                      </Inset>
                    </div>

                    {report.contradictions?.length > 0 && (
                      <Inset className="border border-danger/30 bg-danger/10 space-y-1">
                        <div className="font-bold text-danger">Contradictions Detected ({report.contradictions.length})</div>
                        {report.contradictions.map((c) => (
                          <div key={c.contradiction_id} className="text-ink-2">
                            [{c.severity}] {c.category}: {c.description}
                          </div>
                        ))}
                      </Inset>
                    )}

                    <div className="pt-3 border-t border-line space-y-2">
                      <div className="font-semibold text-ink">Human Investigator Review Gate</div>
                      <div className="flex flex-col sm:flex-row gap-2">
                        <input
                          type="text"
                          value={reviewNotes}
                          onChange={(e) => setReviewNotes(e.target.value)}
                          placeholder="Investigator review notes (optional)..."
                          className="flex-1 h-9 px-3 rounded-control border border-line bg-surface-2 text-ink"
                        />
                        <div className="flex flex-wrap gap-1.5">
                          <Button size="sm" variant="primary" disabled={running} onClick={() => handleHumanReview("APPROVED")}>
                            Approve
                          </Button>
                          <Button size="sm" variant="secondary" disabled={running} onClick={() => handleHumanReview("NEEDS_MORE_INFO")}>
                            Needs Info
                          </Button>
                          <Button size="sm" variant="danger" disabled={running} onClick={() => handleHumanReview("REJECTED")}>
                            Reject
                          </Button>
                        </div>
                      </div>
                    </div>
                  </div>
                </Card>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

export default function DRIOOrchestratorPage() {
  return (
    <Suspense fallback={null}>
      <OrchestratorWorkspaceInner />
    </Suspense>
  );
}

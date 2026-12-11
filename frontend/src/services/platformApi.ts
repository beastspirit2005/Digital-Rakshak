import axios from "axios";
import { api } from "@/lib/api";
import type {
  AgentEvolutionReport,
  DeceptionEnvironment,
  DeceptionIncident,
  DeceptionInteraction,
  DeceptionResource,
  DRIOInvestigationListItem,
  DRIOPlanDetail,
  DRIOReportEnvelope,
  DRIOStartResponse,
  DRIOTaskItem,
  EvaluationDataset,
  RegisteredAgent,
  RegisteredSwarm,
  ThreatIndicator,
} from "@/types/platform";

export const platformApi = {
  // Phase 2 — Agent & Swarm Registry
  async listAgents(): Promise<{ total: number; agents: RegisteredAgent[] }> {
    const res = await axios.get(api("/agents"));
    return res.data;
  },

  async bootstrapRegistry(): Promise<Record<string, unknown>> {
    const res = await axios.post(api("/agents/bootstrap"));
    return res.data;
  },

  async listSwarms(): Promise<{ total: number; swarms: RegisteredSwarm[] }> {
    const res = await axios.get(api("/swarms"));
    return res.data;
  },

  async updateSwarmMode(
    swarmKey: string,
    execution_mode: "ACTIVE" | "STANDBY" | "ISOLATED",
    reason?: string
  ): Promise<Record<string, unknown>> {
    const res = await axios.patch(api(`/swarms/${swarmKey}/mode`), {
      execution_mode,
      reason: reason || `Mode set to ${execution_mode} via Admin UI`,
    });
    return res.data;
  },

  // Phases 3 & 4 — DR-IO Investigative Orchestrator
  async listInvestigations(caseId?: string): Promise<{ total: number; investigations: DRIOInvestigationListItem[] }> {
    const res = await axios.get(api("/investigations"), {
      params: caseId ? { case_id: caseId } : undefined,
    });
    return res.data;
  },

  async startInvestigation(payload: {
    case_id: string;
    max_cost_tier?: "LOW" | "MEDIUM" | "HIGH";
    execute_immediately?: boolean;
  }): Promise<DRIOStartResponse> {
    const res = await axios.post(api("/investigations"), {
      case_id: payload.case_id,
      max_cost_tier: payload.max_cost_tier || "HIGH",
      execute_immediately: payload.execute_immediately ?? true,
    });
    return res.data;
  },

  async getInvestigationPlan(planId: string): Promise<DRIOPlanDetail> {
    const res = await axios.get(api(`/investigations/${planId}/plan`));
    return res.data;
  },

  async getInvestigationTasks(planId: string): Promise<{ plan_id: string; case_id: string; tasks: DRIOTaskItem[] }> {
    const res = await axios.get(api(`/investigations/${planId}/tasks`));
    return res.data;
  },

  async getInvestigationReport(planId: string): Promise<DRIOReportEnvelope> {
    const res = await axios.get(api(`/investigations/${planId}/report`));
    return res.data;
  },

  async reviewInvestigation(
    planId: string,
    review_status: "APPROVED" | "NEEDS_MORE_INFO" | "REJECTED" | "ESCALATED",
    review_notes?: string
  ): Promise<{ report_id: string; plan_id: string; human_review_status: string; reviewed_by: string }> {
    const res = await axios.post(api(`/investigations/${planId}/review`), {
      review_status,
      review_notes,
    });
    return res.data;
  },

  // Phase 7 — DR-DAE Defensive Deception Engine
  async listDeceptionEnvironments(): Promise<DeceptionEnvironment[]> {
    const res = await axios.get(api("/deception/environments"));
    return res.data;
  },

  async resetDeceptionEnvironment(envKey: string): Promise<Record<string, unknown>> {
    const res = await axios.post(api(`/deception/environments/${envKey}/reset`));
    return res.data;
  },

  async listDeceptionResources(envKey?: string): Promise<DeceptionResource[]> {
    const res = await axios.get(api("/deception/resources"), {
      params: envKey ? { env_key: envKey } : undefined,
    });
    return res.data;
  },

  async createCanaryResource(payload: {
    env_key?: string;
    resource_key: string;
    resource_type: string;
    route_or_identifier: string;
  }): Promise<Record<string, unknown>> {
    const res = await axios.post(api("/deception/resources"), payload);
    return res.data;
  },

  async checkCanaryToken(candidate_token: string, observed_context = "admin_console_sensor"): Promise<Record<string, unknown>> {
    const res = await axios.post(api("/deception/canary/check"), {
      candidate_token,
      observed_context,
    });
    return res.data;
  },

  async listDeceptionInteractions(canaryOnly = false, limit = 50): Promise<DeceptionInteraction[]> {
    const res = await axios.get(api("/deception/interactions"), {
      params: { canary_only: canaryOnly, limit },
    });
    return res.data;
  },

  async listDeceptionIncidents(status?: string, limit = 50): Promise<DeceptionIncident[]> {
    const res = await axios.get(api("/deception/incidents"), {
      params: { ...(status ? { status } : {}), limit },
    });
    return res.data;
  },

  async updateDeceptionIncidentStatus(incidentId: string, status: string, notes?: string): Promise<Record<string, unknown>> {
    const res = await axios.patch(api(`/deception/incidents/${incidentId}/status`), {
      status,
      notes,
    });
    return res.data;
  },

  async listDeceptionIndicators(activeOnly = false, limit = 100): Promise<{
    intelligence_distinction: string;
    count: number;
    indicators: ThreatIndicator[];
  }> {
    const res = await axios.get(api("/deception/indicators"), {
      params: { active_only: activeOnly, limit },
    });
    return res.data;
  },

  // Phase 10 — Agent Evolution Framework
  async getEvaluationDatasets(): Promise<{ total: number; datasets: EvaluationDataset[] }> {
    const res = await axios.get(api("/agents/evolution/datasets"));
    return res.data;
  },

  async getAgentEvolution(agentKey: string): Promise<AgentEvolutionReport> {
    const res = await axios.get(api(`/agents/${agentKey}/evolution`));
    return res.data;
  },

  async registerCandidateGeneration(
    agentKey: string,
    payload: { version: string; generation_number: number; model_version: string; changelog: string }
  ): Promise<Record<string, unknown>> {
    const res = await axios.post(api(`/agents/${agentKey}/generations`), payload);
    return res.data;
  },

  async evaluateCandidateGeneration(
    agentKey: string,
    version: string,
    payload: { dataset_key?: string; baseline_version?: string }
  ): Promise<Record<string, unknown>> {
    const res = await axios.post(api(`/agents/${agentKey}/generations/${version}/evaluate`), payload);
    return res.data;
  },

  async runShadowExecution(agentKey: string, version: string, traffic_percent = 100): Promise<Record<string, unknown>> {
    const res = await axios.post(api(`/agents/${agentKey}/generations/${version}/shadow`), {
      traffic_percent,
    });
    return res.data;
  },

  async configureCanary(agentKey: string, version: string, traffic_percent = 10): Promise<Record<string, unknown>> {
    const res = await axios.post(api(`/agents/${agentKey}/generations/${version}/canary`), {
      traffic_percent,
      tenant_allowlist: [],
    });
    return res.data;
  },

  async promoteGeneration(
    agentKey: string,
    version: string,
    guardian_approved: boolean,
    notes?: string
  ): Promise<Record<string, unknown>> {
    const res = await axios.post(api(`/agents/${agentKey}/generations/${version}/promote`), {
      guardian_approved,
      notes,
    });
    return res.data;
  },

  async rollbackAgentGeneration(agentKey: string, reason: string, target_version?: string): Promise<Record<string, unknown>> {
    const res = await axios.post(api(`/agents/${agentKey}/rollback`), {
      target_version: target_version || undefined,
      reason,
    });
    return res.data;
  },
};

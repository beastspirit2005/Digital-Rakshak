/**
 * Guardian API Client
 * Wraps all protected backend endpoints under /api/v1/guardian/
 */

import axios from "axios";
import { api } from "@/lib/api";
import {
  PlatformPulse,
  IncidentSummary,
  IncidentDetail,
  RecoveryPlanSummary,
  GuardianEngineInfo,
  GuardianSettings,
} from "@/types/guardian";
import type { GuardianSwarmSummary } from "@/types/platform";

export const guardianApi = {
  // Platform Pulse
  async getPulse(): Promise<PlatformPulse> {
    const res = await axios.get(api("/guardian/pulse"));
    return res.data;
  },

  // Engines
  async getEngines(): Promise<GuardianEngineInfo[]> {
    const res = await axios.get(api("/guardian/engines"));
    return res.data;
  },

  async getEngineDetail(name: string): Promise<GuardianEngineInfo> {
    const res = await axios.get(api(`/guardian/engines/${name}`));
    return res.data;
  },

  async updateEngineAutonomy(engine_name: string, autonomy_level: string): Promise<any> {
    const res = await axios.patch(api("/guardian/settings/engine-autonomy"), {
      engine_name,
      autonomy_level,
    });
    return res.data;
  },

  // Incidents
  async getIncidents(params?: {
    severity?: string;
    status?: string;
    limit?: number;
    offset?: number;
  }): Promise<IncidentSummary[]> {
    const res = await axios.get(api("/guardian/incidents"), { params });
    return res.data;
  },

  async getIncidentDetail(id: string): Promise<IncidentDetail> {
    const res = await axios.get(api(`/guardian/incidents/${id}`));
    return res.data;
  },

  async createManualIncident(data: {
    title: string;
    description?: string;
    severity?: string;
    affected_subsystems?: string[];
    notes?: string;
  }): Promise<any> {
    const res = await axios.post(api("/guardian/incidents"), data);
    return res.data;
  },

  async updateIncidentStatus(id: string, target_status: string, notes?: string): Promise<any> {
    const res = await axios.patch(api(`/guardian/incidents/${id}/status`), null, {
      params: { target_status, notes },
    });
    return res.data;
  },

  // Recovery Plans
  async getRecoveryPlans(params?: {
    status?: string;
    incident_id?: string;
    limit?: number;
  }): Promise<RecoveryPlanSummary[]> {
    const res = await axios.get(api("/guardian/recovery"), { params });
    return res.data;
  },

  async getRecoveryPlanDetail(id: string): Promise<any> {
    const res = await axios.get(api(`/guardian/recovery/${id}`));
    return res.data;
  },

  async approveRecoveryPlan(id: string, notes?: string): Promise<any> {
    const res = await axios.post(api(`/guardian/recovery/${id}/approve`), { notes });
    return res.data;
  },

  async rejectRecoveryPlan(id: string, reason: string): Promise<any> {
    const res = await axios.post(api(`/guardian/recovery/${id}/reject`), { reason });
    return res.data;
  },

  // Settings
  async getSettings(): Promise<GuardianSettings> {
    const res = await axios.get(api("/guardian/settings"));
    return res.data;
  },

  // Phase 6 — Guardian Multi-Swarm Supervision
  async getSupervisedSwarms(): Promise<{ guardian_reachable?: boolean; guardian_certified?: boolean; swarms: GuardianSwarmSummary[] }> {
    const res = await axios.get(api("/guardian/swarms"));
    return res.data;
  },

  async getSupervisedSwarmHealth(swarmKey: string): Promise<Record<string, unknown>> {
    const res = await axios.get(api(`/guardian/swarms/${swarmKey}/health`));
    return res.data;
  },

  async triggerSwarmFailover(
    swarmKey: string,
    payload: { reason: string; target_standby_version?: string }
  ): Promise<Record<string, unknown>> {
    const res = await axios.post(api(`/guardian/swarms/${swarmKey}/failover`), payload);
    return res.data;
  },

  async isolateSupervisedSwarm(
    swarmKey: string,
    payload: { execution_mode: "ACTIVE" | "STANDBY" | "ISOLATED"; reason: string }
  ): Promise<Record<string, unknown>> {
    const res = await axios.post(api(`/guardian/swarms/${swarmKey}/isolate`), payload);
    return res.data;
  },

  async rollbackSupervisedSwarm(
    swarmKey: string,
    payload: { target_version?: string; reason: string }
  ): Promise<Record<string, unknown>> {
    const res = await axios.post(api(`/guardian/swarms/${swarmKey}/rollback`), payload);
    return res.data;
  },
};

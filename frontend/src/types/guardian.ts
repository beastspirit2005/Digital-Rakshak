/**
 * TypeScript Interfaces for Rakshak Guardian
 */

export interface SubsystemStatus {
  subsystem: string;
  status: "HEALTHY" | "DEGRADED" | "DOWN" | "UNKNOWN";
  latency_ms?: number;
  error_message?: string;
  metrics: Record<string, any>;
  checked_at: string;
}

export interface PlatformPulse {
  snapshot_id: string;
  overall_status: "HEALTHY" | "DEGRADED" | "CRITICAL" | "UNKNOWN";
  subsystems: SubsystemStatus[];
  active_incident_count: number;
  p0_count: number;
  p1_count: number;
  generated_at: string;
}

export interface IncidentSummary {
  id: string;
  incident_number: number;
  title: string;
  severity: "P0" | "P1" | "P2" | "P3" | "P4";
  status: "DETECTED" | "TRIAGING" | "RECOVERING" | "VERIFYING" | "RESOLVED" | "ESCALATED" | "CLOSED" | "FALSE_POSITIVE";
  source_engine?: string;
  affected_subsystems: string[];
  detected_at: string;
  resolved_at?: string;
}

export interface IncidentTimelineEntry {
  id: string;
  event_type: string;
  engine_name?: string;
  actor?: string;
  payload: Record<string, any>;
  previous_hash: string;
  event_hash: string;
  created_at: string;
}

export interface IncidentDetail {
  id: string;
  incident_number: number;
  title: string;
  description?: string;
  severity: "P0" | "P1" | "P2" | "P3" | "P4";
  status: string;
  source_engine?: string;
  affected_subsystems: string[];
  affected_workflows: string[];
  root_cause_hypothesis?: string;
  confidence_score: number;
  initial_telemetry: Record<string, any>;
  detected_at: string;
  resolved_at?: string;
  escalated_at?: string;
  timeline: IncidentTimelineEntry[];
}

export interface RecoveryPlanSummary {
  id: string;
  incident_id: string;
  proposed_by_engine: string;
  action_type: string;
  action_description?: string;
  risk_level: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  requires_approval: boolean;
  status: "PROPOSED" | "PENDING_APPROVAL" | "APPROVED" | "REJECTED" | "EXECUTING" | "COMPLETED" | "FAILED" | "ROLLED_BACK";
  created_at: string;
}

export interface GuardianEngineInfo {
  id: string;
  engine_name: string;
  version: string;
  description?: string;
  status: string;
  autonomy_level: "L0" | "L1" | "L2" | "L3";
  health_status: string;
  last_heartbeat?: string;
  configuration: Record<string, any>;
  live_health_report?: Record<string, any>;
}

export interface GuardianSettings {
  observation_interval_seconds: number;
  heartbeat_timeout_seconds: number;
  default_autonomy_level: string;
  max_auto_retries: number;
  cooldown_minutes: number;
  escalation_timeout_minutes: number;
}

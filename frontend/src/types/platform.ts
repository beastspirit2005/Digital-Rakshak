export interface AgentCapabilitySummary {
  capability_key: string;
  supported_tasks: string[];
  supported_evidence_types: string[];
  expected_latency_ms: number;
  cost_tier: string;
}

export interface RegisteredAgent {
  id: string;
  agent_key: string;
  display_name: string;
  owner_subsystem: string;
  current_version: string;
  status: string;
  health_status: string;
  availability: boolean;
  is_reusable: boolean;
  required_permissions: string[];
  capabilities: AgentCapabilitySummary[];
}

export interface SwarmMemberSummary {
  agent_key: string;
  role_in_swarm: string;
  is_required: boolean;
  health_status: string;
  availability: boolean;
}

export interface RegisteredSwarm {
  id: string;
  swarm_key: string;
  name: string;
  category: string;
  priority: string;
  current_version: string;
  execution_mode: "ACTIVE" | "STANDBY" | "ISOLATED" | string;
  health_status: string;
  security_evaluation_status: string;
  capabilities: string[];
  member_agents: SwarmMemberSummary[];
  last_health_check?: string | null;
}

export interface GuardianSwarmSummary {
  swarm_key: string;
  name: string;
  category: string;
  execution_mode: string;
  current_version: string;
  available_versions: string[];
  capabilities: string[];
  health_status: string;
  circuit_state: string;
  consecutive_failures: number;
  security_evaluation_status: string;
  last_failover_at?: string | null;
  last_health_check?: string | null;
  metrics_snapshot?: Record<string, unknown>;
}

export interface DRIOSelectedAgent {
  objective_id?: string;
  task_type?: string;
  agent_key: string;
  agent_version?: string;
  swarm_key?: string | null;
  selection_score?: number;
  cost_tier?: string;
  expected_latency_ms?: number;
  selection_rationale?: string;
}

export interface DRIOObjectiveItem {
  objective_id: string;
  title: string;
  task_type: string;
  preferred_swarm_key?: string | null;
  priority?: number;
  rationale?: string;
}

export interface DRIOInvestigationListItem {
  plan_id: string;
  case_id: string;
  case_number?: string;
  correlation_id: string;
  fraud_category: string;
  policy_validation_status: string;
  status: string;
  selected_agents: DRIOSelectedAgent[];
  objectives: DRIOObjectiveItem[];
  created_at?: string | null;
}

export interface DRIOPlanDetail extends DRIOInvestigationListItem {
  structured_context: Record<string, unknown>;
  policy_violations: string[];
  updated_at?: string | null;
}

export interface DRIOTaskItem {
  task_id: string;
  agent_id: string;
  agent_version: string;
  task_type: string;
  idempotency_key: string;
  depends_on_task_ids: string[];
  required_permissions: string[];
  status: string;
  attempt_count: number;
  timeout_seconds: number;
  is_idempotent: boolean;
  dispatched_at?: string | null;
  completed_at?: string | null;
}

export interface DRIEReportFinding {
  statement: string;
  classification: "VERIFIED_EVIDENCE" | "ANALYTICAL_INFERENCE" | "UNVERIFIED_INTELLIGENCE" | string;
  source_agent: string;
  task_id: string;
  confidence_score: number;
  evidence_references: string[];
  data_provenance?: Record<string, unknown>;
  limitations: string[];
}

export interface DRIOContradiction {
  contradiction_id: string;
  category: string;
  severity: "LOW" | "MEDIUM" | "HIGH" | string;
  description: string;
  involved_agents: string[];
  involved_task_ids: string[];
}

export interface DRIOReportEnvelope {
  report_id?: string | null;
  plan_id: string;
  case_id: string;
  correlation_id?: string;
  fraud_category?: string;
  overall_decision?: string;
  overall_confidence?: number;
  summary: string;
  objectives?: string[];
  agents_activated?: string[];
  verified_findings: DRIEReportFinding[];
  analytical_inferences: DRIEReportFinding[];
  unverified_intelligence: DRIEReportFinding[];
  contradictions: DRIOContradiction[];
  missing_information: string[];
  next_steps: string[];
  human_review_status: string;
  reviewed_by?: string | null;
  agent_finding_count?: number;
  evidence_reference_count?: number;
  created_at?: string | null;
}

export interface DRIOStartResponse {
  plan_id: string;
  case_id: string;
  correlation_id: string;
  fraud_category: string;
  status: string;
  policy_validation_status: string;
  policy_violations: string[];
  selected_agents: DRIOSelectedAgent[];
  task_count: number;
  report: DRIOReportEnvelope;
}

export interface DeceptionEnvironment {
  id: string;
  env_key: string;
  name: string;
  status: string;
  boundary_mode: string;
  outbound_network_policy: string;
  max_requests_per_minute: number;
  last_reset_at?: string | null;
  config_metadata: Record<string, unknown>;
  created_at?: string | null;
}

export interface DeceptionResource {
  id: string;
  environment_id: string;
  resource_key: string;
  resource_type: string;
  route_or_identifier: string;
  canary_token_prefix: string;
  is_active: boolean;
  hit_count: number;
  created_at?: string | null;
}

export interface DeceptionInteraction {
  id: string;
  environment_id: string;
  resource_id?: string | null;
  session_identifier: string;
  sequence_number: number;
  network_indicator?: string | null;
  user_agent?: string | null;
  http_method: string;
  endpoint_path: string;
  attempted_resource?: string | null;
  payload_sha256?: string | null;
  sanitized_payload_excerpt?: string | null;
  canary_triggered: boolean;
  previous_hash: string;
  event_hash: string;
  observed_at?: string | null;
}

export interface DeceptionIncident {
  id: string;
  incident_code: string;
  environment_id: string;
  primary_interaction_id?: string | null;
  threat_category: string;
  severity: string;
  status: string;
  attacker_session_id: string;
  behavior_tags: string[];
  defensive_actions_taken: string[];
  analysis_summary: string;
  confidence_score: number;
  guardian_notified: boolean;
  detected_at?: string | null;
  updated_at?: string | null;
}

export interface ThreatIndicator {
  id: string;
  incident_id?: string | null;
  indicator_type: string;
  indicator_value: string;
  classification: string;
  confidence_score: number;
  hit_count: number;
  is_active_block: boolean;
  first_seen_at?: string | null;
  last_seen_at?: string | null;
}

export interface EvaluationDataset {
  dataset_key: string;
  title?: string;
  domain?: string;
  case_count?: number;
  description?: string;
}

export interface AgentReleaseRecord {
  release_id: string;
  version: string;
  generation_number: number;
  previous_approved_version?: string | null;
  rollback_target_version?: string | null;
  lifecycle_stage: string;
  shadow_enabled: boolean;
  shadow_runs_count: number;
  shadow_agreement_rate: number;
  canary_traffic_percent: number;
  is_approved: boolean;
  guardian_release_approved: boolean;
  human_approved_by?: string | null;
  created_at?: string | null;
}

export interface AgentEvaluationRecord {
  evaluation_id: string;
  candidate_version: string;
  baseline_version?: string | null;
  dataset_key?: string | null;
  accuracy: number;
  precision: number;
  recall: number;
  false_positive_rate: number;
  false_negative_rate: number;
  evidence_grounding_score: number;
  avg_latency_ms: number;
  resource_consumption_mb: number;
  security_robustness_score: number;
  reliability_rate: number;
  regression_delta: number;
  overall_passed: boolean;
  failure_reasons: string[];
  evaluated_at?: string | null;
}

export interface AgentEvolutionReport {
  agent_key: string;
  active_production_version: string;
  status: string;
  health_status: string;
  releases: AgentReleaseRecord[];
  evaluations: AgentEvaluationRecord[];
}

export interface VoiceToolSummary {
  name: string;
  action_type: string;
  requires_confirmation: boolean;
  description: string;
}

export interface VoiceProfileInfo {
  role: string;
  assistant_profile: string;
  display_name: string;
  system_instructions: string;
  role_knowledge: Record<string, string>;
  permission_profile: Record<string, unknown>;
  response_guidelines: string[];
  audit_requirements: string[];
  permitted_tools: VoiceToolSummary[];
  allowed_routes: string[];
}

export interface VoiceTtsPayload {
  text_for_speech: string;
  language: string;
  bcp47_locale: string;
  voice_profile: string;
  masked: boolean;
  synthesis_mode: string;
}

export interface VoiceActionSummary {
  id: string;
  tool_name: string;
  action_type: string;
  status: string;
  requires_confirmation: boolean;
  navigation_route?: string | null;
  result_summary: Record<string, unknown>;
}

export interface VoiceSessionResponse {
  id: string;
  user_id?: string;
  session_code: string;
  role_snapshot: string;
  assistant_profile: string;
  preferred_language: string;
  status: string;
  started_at?: string | null;
}

export interface VoiceTurnResponse {
  turn_id: string;
  turn_number: number;
  assistant_profile?: string;
  detected_language: string;
  user_transcript?: string;
  intent_name: string;
  prompt_injection_flagged: boolean;
  response_text: string;
  tts: VoiceTtsPayload;
  action: VoiceActionSummary | null;
  stt_source?: string;
}

export interface VoiceSessionDetailResponse {
  id: string;
  user_id?: string;
  session_code: string;
  role_snapshot: string;
  preferred_language: string;
  status: string;
  turns: Array<{
    id: string;
    turn_number: number;
    detected_language: string;
    raw_transcript_masked: string;
    intent_name: string | null;
    prompt_injection_flagged: boolean;
    spoken_response_masked: string;
    created_at?: string | null;
  }>;
}

export interface VoiceAuditEventSummary {
  id: string;
  session_id?: string | null;
  action_id?: string | null;
  actor_user_id?: string | null;
  actor_role: string;
  event_type: string;
  outcome: string;
  detail_json: Record<string, unknown>;
  created_at?: string | null;
}

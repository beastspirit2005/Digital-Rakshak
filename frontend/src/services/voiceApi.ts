import axios from "axios";
import { api } from "@/lib/api";
import type {
  VoiceAuditEventSummary,
  VoiceProfileInfo,
  VoiceSessionDetailResponse,
  VoiceSessionResponse,
  VoiceTurnResponse,
} from "@/types/voice";

function authHeaders(token?: string | null): Record<string, string> {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export interface VoiceTurnContext {
  current_route?: string;
  case_number?: string;
}

export const voiceApi = {
  async getProfile(token?: string | null): Promise<VoiceProfileInfo> {
    const res = await axios.get(api("/voice/profile"), { headers: authHeaders(token) });
    return res.data;
  },

  async getPermittedTools(token?: string | null): Promise<VoiceProfileInfo> {
    const res = await axios.get(api("/voice/tools"), { headers: authHeaders(token) });
    return res.data;
  },

  async createSession(
    preferredLanguage = "en",
    token?: string | null
  ): Promise<VoiceSessionResponse> {
    const res = await axios.post(
      api("/voice/sessions"),
      { preferred_language: preferredLanguage },
      { headers: authHeaders(token) }
    );
    return res.data;
  },

  async listSessions(limit = 15, token?: string | null): Promise<VoiceSessionResponse[]> {
    const res = await axios.get(api("/voice/sessions"), {
      params: { limit },
      headers: authHeaders(token),
    });
    return res.data;
  },

  async getSessionDetail(sessionId: string, token?: string | null): Promise<VoiceSessionDetailResponse> {
    const res = await axios.get(api(`/voice/sessions/${sessionId}`), {
      headers: authHeaders(token),
    });
    return res.data;
  },

  async listAuditEvents(
    limit = 30,
    token?: string | null,
    mineOnly = false
  ): Promise<VoiceAuditEventSummary[]> {
    const res = await axios.get(api("/voice/audit"), {
      params: { limit, ...(mineOnly ? { mine_only: true } : {}) },
      headers: authHeaders(token),
    });
    return res.data;
  },

  async submitTurn(
    sessionId: string,
    text: string,
    token?: string | null,
    context?: VoiceTurnContext
  ): Promise<VoiceTurnResponse> {
    const res = await axios.post(
      api(`/voice/sessions/${sessionId}/turns`),
      { text, ...(context ? { context } : {}) },
      { headers: authHeaders(token) }
    );
    return res.data;
  },

  async submitAudioTurn(
    sessionId: string,
    audioBlob: Blob,
    filename = "voice.webm",
    token?: string | null,
    context?: VoiceTurnContext
  ): Promise<VoiceTurnResponse> {
    const formData = new FormData();
    formData.append("file", audioBlob, filename);
    if (context?.current_route) formData.append("current_route", context.current_route);
    if (context?.case_number) formData.append("case_number", context.case_number);
    const res = await axios.post(api(`/voice/sessions/${sessionId}/turns/audio`), formData, {
      headers: { ...authHeaders(token), "Content-Type": "multipart/form-data" },
    });
    return res.data;
  },

  async confirmAction(
    actionId: string,
    decision: "CONFIRMED" | "REJECTED",
    reason?: string,
    token?: string | null
  ): Promise<{ action_id: string; status: string; approval_id: string; result_summary?: Record<string, unknown> }> {
    const res = await axios.post(
      api(`/voice/actions/${actionId}/confirm`),
      {
        decision,
        confirmation_channel: "UI_EXPLICIT_BUTTON",
        reason,
      },
      { headers: authHeaders(token) }
    );
    return res.data;
  },
};

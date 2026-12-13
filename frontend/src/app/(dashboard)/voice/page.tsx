"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ShieldCheck, Navigation, Lock, Terminal, History, FileText, RefreshCw } from "lucide-react";

import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader, Inset } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Rise } from "@/components/ui/motion";
import { useToast } from "@/components/ui/toast";
import { VoiceAssistantPanel } from "@/components/voice/VoiceAssistantPanel";
import { formatApiError } from "@/lib/api";
import { useAuthStore } from "@/lib/auth-store";
import { useVoiceStore } from "@/lib/voice-store";
import { voiceApi } from "@/services/voiceApi";
import type {
  VoiceAuditEventSummary,
  VoiceProfileInfo,
  VoiceSessionResponse,
  VoiceTurnResponse,
} from "@/types/voice";

export default function VoiceIntelligencePage() {
  const toast = useToast();
  const { token, user } = useAuthStore();
  const { replaceTurns } = useVoiceStore();

  const [tab, setTab] = useState<"assistant" | "history" | "audit">("assistant");
  const [profile, setProfile] = useState<VoiceProfileInfo | null>(null);
  const [sessions, setSessions] = useState<VoiceSessionResponse[]>([]);
  const [auditEvents, setAuditEvents] = useState<VoiceAuditEventSummary[]>([]);
  const [auditMineOnly, setAuditMineOnly] = useState(true);
  const [loadingLogs, setLoadingLogs] = useState(false);

  useEffect(() => {
    let active = true;
    const resetTimer = setTimeout(() => {
      if (!active) return;
      setProfile(null);
      setSessions([]);
      setAuditEvents([]);
      setTab("assistant");
    }, 0);
    if (!token || !user?.id) {
      return () => {
        active = false;
        clearTimeout(resetTimer);
      };
    }
    (async () => {
      try {
        const res = await voiceApi.getProfile(token);
        if (active) setProfile(res);
      } catch {
        // Panel shows detailed profile error cleanly
      }
    })();
    return () => {
      active = false;
      clearTimeout(resetTimer);
    };
  }, [token, user?.id]);

  const loadHistoryAndAudit = async (mineOnlyOverride?: boolean) => {
    if (!token || !user?.id) return;
    const onlyMine = mineOnlyOverride ?? auditMineOnly;
    setLoadingLogs(true);
    try {
      const [sessList, audits] = await Promise.all([
        voiceApi.listSessions(20, token),
        voiceApi.listAuditEvents(30, token, onlyMine),
      ]);
      setSessions(sessList || []);
      setAuditEvents(audits || []);
    } catch (err) {
      toast("danger", formatApiError(err, "Unable to load session history or audit records."));
    } finally {
      setLoadingLogs(false);
    }
  };

  const handleTabSwitch = (nextTab: "assistant" | "history" | "audit") => {
    setTab(nextTab);
    if (nextTab !== "assistant") {
      void loadHistoryAndAudit();
    }
  };

  const handleLoadSession = async (sess: VoiceSessionResponse) => {
    if (sess.user_id && user?.id && sess.user_id !== user.id) {
      toast("danger", "Cannot load a voice session belonging to a different account.");
      return;
    }
    try {
      const detail = await voiceApi.getSessionDetail(sess.id, token);
      const restoredTurns: VoiceTurnResponse[] = (detail.turns || []).map((t) => ({
        turn_id: t.id,
        turn_number: t.turn_number,
        detected_language: t.detected_language,
        user_transcript: t.raw_transcript_masked,
        intent_name: t.intent_name || "HISTORICAL_TURN",
        prompt_injection_flagged: t.prompt_injection_flagged,
        response_text: t.spoken_response_masked,
        tts: {
          text_for_speech: t.spoken_response_masked,
          language: t.detected_language,
          bcp47_locale: t.detected_language === "hi" ? "hi-IN" : "en-IN",
          voice_profile: "restored",
          masked: true,
          synthesis_mode: "web_speech_or_client_tts",
        },
        action: null,
      }));
      replaceTurns(sess, restoredTurns);
      setTab("assistant");
      toast("success", `Loaded session ${sess.session_code} (${restoredTurns.length} turns).`);
    } catch (err) {
      toast("danger", formatApiError(err, "Could not load past session."));
    }
  };

  return (
    <div className="space-y-6 pt-2">
      <Rise>
        <PageHeader
          title="DR-VIS Voice Command Center"
          sub="Full-screen role assistant, past session history, and security audit trail—or open the floating dock anytime with Ctrl+J."
          actions={
            <div className="flex items-center gap-2">
              <Badge tone="accent">
                <ShieldCheck className="w-3.5 h-3.5 mr-1" />
                Role: {(user?.role || "citizen").toUpperCase()}
              </Badge>
              {tab !== "assistant" && (
                <Button variant="secondary" size="sm" onClick={() => void loadHistoryAndAudit()} loading={loadingLogs}>
                  <RefreshCw className="w-3.5 h-3.5 mr-1" />
                  Refresh
                </Button>
              )}
            </div>
          }
        />
      </Rise>

      <div className="flex flex-wrap gap-2 border-b border-line pb-3">
        <Button size="sm" variant={tab === "assistant" ? "primary" : "secondary"} onClick={() => handleTabSwitch("assistant")}>
          Live Assistant
        </Button>
        <Button size="sm" variant={tab === "history" ? "primary" : "secondary"} onClick={() => handleTabSwitch("history")}>
          <History className="w-3.5 h-3.5 mr-1" />
          Past Sessions ({sessions.length})
        </Button>
        <Button size="sm" variant={tab === "audit" ? "primary" : "secondary"} onClick={() => handleTabSwitch("audit")}>
          <FileText className="w-3.5 h-3.5 mr-1" />
          Voice Audit Log ({auditEvents.length})
        </Button>
      </div>

      {tab === "assistant" && (
        <Rise index={1}>
          <VoiceAssistantPanel key={user?.id || "anon"} />
        </Rise>
      )}

      {tab === "history" && (
        <Card>
          <CardHeader title="Recent Voice Sessions" sub="Click any session to restore its turns into the assistant" />
          <div className="p-5 space-y-2.5 text-xs">
            {sessions.length === 0 ? (
              <div className="py-8 text-center text-ink-3">No previous voice sessions recorded yet.</div>
            ) : (
              sessions.map((s) => (
                <Inset key={s.id} className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="font-mono font-bold text-ink">{s.session_code}</div>
                    <div className="text-ink-3">
                      Role: {s.role_snapshot} • Language: {s.preferred_language} • Status: {s.status}
                    </div>
                  </div>
                  <Button size="sm" variant="secondary" onClick={() => handleLoadSession(s)}>
                    Restore Session
                  </Button>
                </Inset>
              ))
            )}
          </div>
        </Card>
      )}

      {tab === "audit" && (
        <Card>
          <CardHeader
            title="DR-VIS Security & Action Audit Log"
            sub="Immutable log of permitted, denied, injection-blocked, and confirmed turns"
            action={
              user?.role === "admin" ? (
                <div className="flex items-center gap-1.5 text-xs">
                  <Button
                    size="sm"
                    variant={auditMineOnly ? "primary" : "secondary"}
                    onClick={() => {
                      setAuditMineOnly(true);
                      void loadHistoryAndAudit(true);
                    }}
                  >
                    My Audit Events
                  </Button>
                  <Button
                    size="sm"
                    variant={!auditMineOnly ? "primary" : "secondary"}
                    onClick={() => {
                      setAuditMineOnly(false);
                      void loadHistoryAndAudit(false);
                    }}
                  >
                    All Roles (Admin)
                  </Button>
                </div>
              ) : undefined
            }
          />
          <div className="p-5 space-y-2 text-xs">
            {auditEvents.length === 0 ? (
              <div className="py-8 text-center text-ink-3">No voice audit events recorded yet.</div>
            ) : (
              auditEvents.map((ev) => (
                <Inset key={ev.id} className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="font-mono font-semibold text-ink">{ev.event_type}</div>
                    <div className="text-ink-3">
                      Actor Role: {ev.actor_role}
                      {ev.actor_user_id && user?.id && (
                        <span> · {ev.actor_user_id === user.id ? "Your account" : `Account ${ev.actor_user_id.slice(0, 8)}`}</span>
                      )}
                      {" "}• {ev.created_at ? new Date(ev.created_at).toLocaleString() : ""}
                    </div>
                  </div>
                  <Badge tone={ev.outcome.includes("DENIED") || ev.outcome.includes("BLOCKED") ? "danger" : "success"}>
                    {ev.outcome}
                  </Badge>
                </Inset>
              ))
            )}
          </div>
        </Card>
      )}

      {profile && (
        <Rise index={2}>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card>
              <CardHeader
                title="Role Boundaries & Safety Rules"
                sub={profile.display_name}
              />
              <div className="px-6 pb-6 space-y-3 text-xs text-ink-2">
                <Inset className="p-3 space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-ink">
                    <Lock className="w-3.5 h-3.5 text-accent" />
                    System Guardrails
                  </div>
                  <p className="leading-relaxed text-ink-3">{profile.system_instructions}</p>
                </Inset>
                <div className="space-y-1.5">
                  <div className="font-semibold text-ink">Response Guidelines</div>
                  <ul className="list-disc pl-4 space-y-1 text-ink-3">
                    {profile.response_guidelines.map((rule) => (
                      <li key={rule}>{rule}</li>
                    ))}
                  </ul>
                </div>
              </div>
            </Card>

            <Card>
              <CardHeader
                title="Allowlisted Routes & Tools"
                sub="Only routes authorized for your authenticated session can be opened"
              />
              <div className="px-6 pb-6 space-y-4">
                <div>
                  <div className="text-xs font-semibold text-ink mb-2 flex items-center gap-1.5">
                    <Navigation className="w-3.5 h-3.5 text-emerald-400" />
                    Permitted Routes ({profile.allowed_routes.length})
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {profile.allowed_routes.map((route) => (
                      <Link
                        key={route}
                        href={route}
                        className="text-[11px] font-mono px-2.5 py-1 rounded-pill border border-line bg-surface-2 hover:bg-surface-3 text-ink-2 transition-colors"
                      >
                        {route}
                      </Link>
                    ))}
                  </div>
                </div>

                <div>
                  <div className="text-xs font-semibold text-ink mb-2 flex items-center gap-1.5">
                    <Terminal className="w-3.5 h-3.5 text-amber-400" />
                    Approved Tools ({profile.permitted_tools.length})
                  </div>
                  <div className="space-y-1.5">
                    {profile.permitted_tools.map((tool) => (
                      <div
                        key={tool.name}
                        className="p-2 rounded-control border border-line bg-surface-2/60 flex items-start justify-between gap-2 text-xs"
                      >
                        <div>
                          <div className="font-mono font-semibold text-ink">{tool.name}</div>
                          <div className="text-ink-3 text-[11px]">{tool.description}</div>
                        </div>
                        <Badge tone={tool.requires_confirmation ? "peach" : "success"}>
                          {tool.requires_confirmation ? "Confirm Required" : "Read / Nav"}
                        </Badge>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </Card>
          </div>
        </Rise>
      )}
    </div>
  );
}

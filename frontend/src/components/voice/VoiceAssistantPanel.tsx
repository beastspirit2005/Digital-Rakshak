"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, Globe, Lock, Navigation, Send, ShieldCheck, Volume2, VolumeX, XCircle } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, Inset } from "@/components/ui/card";
import { useToast } from "@/components/ui/toast";
import { formatApiError } from "@/lib/api";
import { useAuthStore } from "@/lib/auth-store";
import { voiceApi } from "@/services/voiceApi";
import type { VoiceActionSummary, VoiceProfileInfo, VoiceSessionResponse, VoiceTurnResponse } from "@/types/voice";

const PROFILE_PROMPTS: Record<string, string[]> = {
  CITIZEN_ASSISTANT: [
    "Mera UPI paisa kat gaya scam hua madad karo",
    "What evidence should I submit?",
    "My complaint status",
    "Open report",
  ],
  POLICE_ASSISTANT: [
    "Show my assigned cases",
    "Explain investigation evidence custody",
    "Open workbench",
  ],
  BANK_ASSISTANT: [
    "Review bank escalations",
    "Review permitted transactions",
    "Explain bank freeze procedures",
  ],
  ADMIN_ASSISTANT: [
    "Show guardian health summary",
    "Show swarm status",
    "Review security incidents",
    "List pending approvals",
  ],
};

export function VoiceAssistantPanel() {
  const router = useRouter();
  const toast = useToast();
  const { token } = useAuthStore();

  const [profile, setProfile] = useState<VoiceProfileInfo | null>(null);
  const [session, setSession] = useState<VoiceSessionResponse | null>(null);
  const [language, setLanguage] = useState<"en" | "hi" | "hi-Latn">("en");
  const [inputText, setInputText] = useState("");
  const [busy, setBusy] = useState(false);
  const [speakResponses, setSpeakResponses] = useState(false);
  const [turns, setTurns] = useState<VoiceTurnResponse[]>([]);
  const [pendingAction, setPendingAction] = useState<VoiceActionSummary | null>(null);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const p = await voiceApi.getProfile(token);
        if (active) setProfile(p);
      } catch {
        // Rendered inside authenticated dashboard; gracefully stay idle if offline
      }
    })();
    return () => {
      active = false;
    };
  }, [token]);

  const ensureSession = async (): Promise<VoiceSessionResponse> => {
    if (session && session.status === "ACTIVE") return session;
    const created = await voiceApi.createSession(language, token);
    setSession(created);
    return created;
  };

  const speakMasked = (text: string, locale: string) => {
    if (!speakResponses || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(text);
      utter.lang = locale;
      window.speechSynthesis.speak(utter);
    } catch {
      // Ignore browser TTS restriction errors cleanly
    }
  };

  const handleSend = async (promptOverride?: string) => {
    const query = (promptOverride ?? inputText).trim();
    if (!query || busy) return;
    setBusy(true);
    try {
      const sess = await ensureSession();
      const res = await voiceApi.submitTurn(sess.id, query, token);
      setTurns((prev) => [...prev, res]);
      if (!promptOverride) setInputText("");

      if (res.action?.requires_confirmation && res.action.status === "PENDING_CONFIRMATION") {
        setPendingAction(res.action);
      } else {
        setPendingAction(null);
      }

      if (res.action?.status === "EXECUTED" && res.action.navigation_route && profile?.allowed_routes.includes(res.action.navigation_route)) {
        toast("success", `Permitted route ready: ${res.action.navigation_route}`);
      }
      if (res.tts?.text_for_speech) {
        speakMasked(res.tts.text_for_speech, res.tts.bcp47_locale || "en-IN");
      }
    } catch (err) {
      toast("danger", formatApiError(err, "Voice assistant request could not be completed."));
    } finally {
      setBusy(false);
    }
  };

  const handleConfirm = async (decision: "CONFIRMED" | "REJECTED") => {
    if (!pendingAction || busy) return;
    setBusy(true);
    try {
      const result = await voiceApi.confirmAction(pendingAction.id, decision, undefined, token);
      toast("success", `Action ${result.status.toLowerCase()} via explicit confirmation.`);
      setPendingAction(null);
    } catch (err) {
      toast("danger", formatApiError(err, "Confirmation failed."));
    } finally {
      setBusy(false);
    }
  };

  const prompts = PROFILE_PROMPTS[profile?.assistant_profile || "CITIZEN_ASSISTANT"] || PROFILE_PROMPTS.CITIZEN_ASSISTANT;

  return (
    <Card>
      <CardHeader
        title={profile?.display_name || "DR-VIS Role-Aware Intelligence Assistant"}
        sub="Authenticated session-bound assistant enforcing backend RBAC, PII masking, and explicit non-voice confirmations"
        action={
          <div className="flex items-center gap-2">
            <Badge tone="accent">
              <ShieldCheck className="w-3.5 h-3.5 mr-1" />
              {profile?.assistant_profile || "SHARED_FOUNDATION"}
            </Badge>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setSpeakResponses((v) => !v)}
              title="Toggle spoken PII-masked TTS output"
            >
              {speakResponses ? <Volume2 className="w-4 h-4" /> : <VolumeX className="w-4 h-4" />}
            </Button>
          </div>
        }
      />

      <div className="px-6 pb-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-1.5">
            {prompts.map((p) => (
              <button
                key={p}
                type="button"
                disabled={busy}
                onClick={() => handleSend(p)}
                className="text-xs px-2.5 py-1 rounded-pill border border-line bg-surface-2 hover:bg-surface-3 text-ink-2 transition-colors"
              >
                {p}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-1.5 text-xs text-ink-3">
            <Globe className="w-3.5 h-3.5" />
            <select
              aria-label="Assistant language"
              value={language}
              onChange={(e) => setLanguage(e.target.value as "en" | "hi" | "hi-Latn")}
              className="bg-surface-2 border border-line rounded-control px-2 py-1 text-xs text-ink"
            >
              <option value="en">English (en-IN)</option>
              <option value="hi">Hindi (hi-IN)</option>
              <option value="hi-Latn">Hinglish</option>
            </select>
          </div>
        </div>

        {turns.length > 0 && (
          <div className="space-y-2.5 max-h-72 overflow-y-auto pr-1">
            {turns.map((t) => (
              <Inset key={t.turn_id} className="p-3.5 space-y-2">
                <div className="flex items-center justify-between gap-2 text-xs text-ink-3">
                  <span>
                    Turn #{t.turn_number} · <strong className="text-ink">{t.intent_name}</strong> ({t.detected_language})
                  </span>
                  {t.action && (
                    <Badge tone={t.action.status === "DENIED_RBAC" ? "danger" : t.action.status === "PENDING_CONFIRMATION" ? "peach" : "success"}>
                      {t.action.status}
                    </Badge>
                  )}
                </div>
                <p className="text-sm text-ink leading-relaxed">{t.response_text}</p>
                {t.action?.navigation_route && profile?.allowed_routes.includes(t.action.navigation_route) && (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => router.push(t.action!.navigation_route!)}
                  >
                    <Navigation className="w-3.5 h-3.5 mr-1" />
                    Go to {t.action.navigation_route}
                  </Button>
                )}
              </Inset>
            ))}
          </div>
        )}

        {pendingAction && (
          <Inset className="p-4 border border-accent/40 bg-accent/5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div className="space-y-1">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
                <Lock className="w-3.5 h-3.5 text-accent" />
                Explicit Confirmation Required ({pendingAction.tool_name})
              </div>
              <p className="text-xs text-ink-3">
                Voice requests cannot authorize consequential actions automatically. Confirm or cancel below.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <Button variant="primary" size="sm" disabled={busy} onClick={() => handleConfirm("CONFIRMED")}>
                <CheckCircle2 className="w-4 h-4 mr-1" />
                Confirm
              </Button>
              <Button variant="ghost" size="sm" disabled={busy} onClick={() => handleConfirm("REJECTED")}>
                <XCircle className="w-4 h-4 mr-1" />
                Reject
              </Button>
            </div>
          </Inset>
        )}

        <div className="flex gap-2">
          <input
            type="text"
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleSend()}
            placeholder="Ask your role assistant in English, Hindi, or Hinglish..."
            className="flex-1 h-10 px-3 rounded-control border border-line bg-surface-2 text-sm text-ink placeholder:text-ink-3"
          />
          <Button variant="primary" disabled={busy || !inputText.trim()} onClick={() => handleSend()}>
            <Send className="w-4 h-4 mr-1" />
            Send
          </Button>
        </div>
      </div>
    </Card>
  );
}

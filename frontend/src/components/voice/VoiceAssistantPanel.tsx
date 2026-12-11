"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCircle2, Globe, Lock, Mic, Navigation, Send, ShieldCheck, Square, Volume2, VolumeX, XCircle } from "lucide-react";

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
  const [isRecording, setIsRecording] = useState(false);
  const [profileError, setProfileError] = useState<string | null>(null);
  const [turnError, setTurnError] = useState<string | null>(null);
  const [speakResponses, setSpeakResponses] = useState(false);
  const [turns, setTurns] = useState<VoiceTurnResponse[]>([]);
  const [pendingAction, setPendingAction] = useState<VoiceActionSummary | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<BlobPart[]>([]);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const p = await voiceApi.getProfile(token);
        if (active) {
          setProfile(p);
          setProfileError(null);
        }
      } catch (err) {
        if (active) {
          setProfileError(formatApiError(err, "Unable to load DR-VIS voice profile. Check session authentication."));
        }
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

  const applyTurnResponse = (res: VoiceTurnResponse) => {
    setTurns((prev) => [...prev, res]);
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
  };

  const handleSend = async (promptOverride?: string) => {
    const query = (promptOverride ?? inputText).trim();
    if (!query || busy) return;
    setBusy(true);
    setTurnError(null);
    try {
      const sess = await ensureSession();
      const res = await voiceApi.submitTurn(sess.id, query, token);
      if (!promptOverride) setInputText("");
      applyTurnResponse(res);
    } catch (err) {
      const msg = formatApiError(err, "Voice assistant request could not be completed.");
      setTurnError(msg);
      toast("danger", msg);
    } finally {
      setBusy(false);
    }
  };

  const startMicRecording = async () => {
    if (busy || isRecording) return;
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      toast("danger", "Browser audio recording is unavailable here. Type your message below.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      mediaRecorderRef.current = recorder;
      audioChunksRef.current = [];

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunksRef.current.push(e.data);
      };

      recorder.onstop = async () => {
        const blob = new Blob(audioChunksRef.current, { type: "audio/webm" });
        stream.getTracks().forEach((track) => track.stop());
        if (!blob.size) return;
        setBusy(true);
        setTurnError(null);
        try {
          const sess = await ensureSession();
          const res = await voiceApi.submitAudioTurn(sess.id, blob, "voice.webm", token);
          applyTurnResponse(res);
        } catch (err) {
          const msg = formatApiError(err, "Voice transcription could not be processed.");
          setTurnError(msg);
          toast("danger", msg);
        } finally {
          setBusy(false);
        }
      };

      recorder.start();
      setIsRecording(true);
    } catch {
      toast("danger", "Microphone permission is required for voice capture.");
    }
  };

  const stopMicRecording = () => {
    if (mediaRecorderRef.current && isRecording) {
      mediaRecorderRef.current.stop();
      setIsRecording(false);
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
        {(profileError || turnError) && (
          <Inset className="p-3 border border-danger/40 bg-danger/10 text-xs text-danger">
            {profileError || turnError}
          </Inset>
        )}

        {profile?.permitted_tools && profile.permitted_tools.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-ink-3">
            <span className="font-semibold text-ink-2 mr-1">Permitted tools:</span>
            {profile.permitted_tools.map((tool) => (
              <span
                key={tool.name}
                title={tool.description}
                className="px-2 py-0.5 rounded-pill border border-line bg-surface-2 font-mono text-[10px] text-ink-2"
              >
                {tool.name}
              </span>
            ))}
          </div>
        )}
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
          <Button
            type="button"
            variant={isRecording ? "danger" : "secondary"}
            disabled={busy}
            onClick={isRecording ? stopMicRecording : startMicRecording}
            title={isRecording ? "Stop microphone and send voice turn" : "Speak via microphone"}
            aria-label={isRecording ? "Stop recording voice turn" : "Record voice turn"}
          >
            {isRecording ? <Square className="w-4 h-4 mr-1" /> : <Mic className="w-4 h-4 mr-1" />}
            {isRecording ? "Stop" : "Speak"}
          </Button>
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

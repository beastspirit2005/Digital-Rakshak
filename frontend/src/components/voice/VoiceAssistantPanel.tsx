"use client";

import { useEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import {
  CheckCircle2,
  Compass,
  Globe,
  Lock,
  Mic,
  Navigation,
  RotateCcw,
  Send,
  ShieldCheck,
  Square,
  Volume2,
  VolumeX,
  XCircle,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, Inset } from "@/components/ui/card";
import { useToast } from "@/components/ui/toast";
import { formatApiError } from "@/lib/api";
import { useAuthStore } from "@/lib/auth-store";
import { useVoiceStore, type VoiceLang } from "@/lib/voice-store";
import { cn } from "@/lib/utils";
import { voiceApi, type VoiceTurnContext } from "@/services/voiceApi";
import type { VoiceSessionResponse, VoiceTurnResponse } from "@/types/voice";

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

interface BrowserSpeechRecognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  start: () => void;
  stop: () => void;
}

export interface VoiceAssistantPanelProps {
  compact?: boolean;
}

export function VoiceAssistantPanel({ compact = false }: VoiceAssistantPanelProps) {
  const router = useRouter();
  const pathname = usePathname() || "/";
  const toast = useToast();
  const { token, user } = useAuthStore();

  const {
    ownerUserId,
    profile,
    session,
    language,
    speakResponses,
    autoNavigate,
    turns,
    pendingAction,
    syncOwner,
    setProfile,
    setSession,
    setLanguage,
    setSpeakResponses,
    setAutoNavigate,
    appendTurn,
    setPendingAction,
    resetSession,
  } = useVoiceStore();

  const [inputText, setInputText] = useState("");
  const [busy, setBusy] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [liveCaption, setLiveCaption] = useState("");
  const [profileError, setProfileError] = useState<string | null>(null);
  const [turnError, setTurnError] = useState<string | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<BlobPart[]>([]);
  const speechRecRef = useRef<BrowserSpeechRecognition | null>(null);
  const recordTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const scrollBottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    syncOwner(user?.id ?? null);
  }, [user?.id, syncOwner]);

  useEffect(() => {
    let active = true;
    setProfile(null);
    const timer = setTimeout(() => {
      if (!active) return;
      setTurnError(null);
      setProfileError(null);
      setInputText("");
    }, 0);
    if (!token || !user?.id) {
      return () => {
        active = false;
        clearTimeout(timer);
      };
    }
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
      clearTimeout(timer);
    };
  }, [token, user?.id, setProfile]);

  useEffect(() => {
    scrollBottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns.length, pendingAction]);

  useEffect(() => {
    return () => {
      if (recordTimerRef.current) clearInterval(recordTimerRef.current);
      try {
        speechRecRef.current?.stop();
      } catch {
        // Ignore cleanup errors
      }
    };
  }, []);

  const buildContext = (): VoiceTurnContext => {
    const ctx: VoiceTurnContext = { current_route: pathname };
    const match = pathname.match(/^\/workbench\/workspace\/([^/]+)/);
    if (match?.[1]) {
      ctx.case_number = decodeURIComponent(match[1]);
    }
    return ctx;
  };

  const isSessionOwnershipOrStaleError = (err: unknown): boolean => {
    const maybeAxios = err as { response?: { status?: number; data?: { detail?: string } } };
    const status = maybeAxios?.response?.status;
    const detail = String(maybeAxios?.response?.data?.detail || "");
    if (status === 403 && (/voice session/i.test(detail) || /belongs to/i.test(detail))) {
      return true;
    }
    if (status === 404 && /session not found/i.test(detail)) {
      return true;
    }
    if (status === 400 && /not ACTIVE/i.test(detail)) {
      return true;
    }
    return false;
  };

  const ensureSession = async (forceNew = false): Promise<VoiceSessionResponse> => {
    if (
      !forceNew &&
      session &&
      session.status === "ACTIVE" &&
      user?.id &&
      ownerUserId === user.id &&
      (!session.user_id || session.user_id === user.id)
    ) {
      return session;
    }
    if (forceNew || (session && session.user_id && user?.id && session.user_id !== user.id)) {
      resetSession();
    }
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
      // Ignore browser TTS restrictions cleanly
    }
  };

  const applyTurnResponse = (res: VoiceTurnResponse) => {
    appendTurn(res);
    if (res.action?.requires_confirmation && res.action.status === "PENDING_CONFIRMATION") {
      setPendingAction(res.action);
    } else {
      setPendingAction(null);
    }

    const navRoute = res.action?.navigation_route;
    if (
      res.action?.status === "EXECUTED" &&
      navRoute &&
      profile?.allowed_routes.includes(navRoute)
    ) {
      if (autoNavigate && navRoute !== pathname) {
        toast("success", `Opening ${navRoute}`);
        router.push(navRoute);
      } else {
        toast("success", `Permitted route ready: ${navRoute}`);
      }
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
    const turnCtx = buildContext();
    try {
      let sess = await ensureSession();
      let res: VoiceTurnResponse;
      try {
        res = await voiceApi.submitTurn(sess.id, query, token, turnCtx);
      } catch (firstErr) {
        if (!isSessionOwnershipOrStaleError(firstErr)) throw firstErr;
        sess = await ensureSession(true);
        res = await voiceApi.submitTurn(sess.id, query, token, turnCtx);
      }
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

  const startLiveCaptionPreview = () => {
    if (typeof window === "undefined") return;
    const win = window as unknown as {
      SpeechRecognition?: new () => BrowserSpeechRecognition;
      webkitSpeechRecognition?: new () => BrowserSpeechRecognition;
    };
    const SpeechRec = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!SpeechRec) return;
    try {
      const rec = new SpeechRec();
      rec.lang = language === "hi" ? "hi-IN" : "en-IN";
      rec.interimResults = true;
      rec.continuous = true;
      rec.onresult = (event) => {
        let joined = "";
        for (let i = 0; i < event.results.length; i += 1) {
          joined += `${event.results[i][0]?.transcript || ""} `;
        }
        setLiveCaption(joined.trim());
      };
      rec.onerror = () => {
        // Silent fallback to server Whisper transcription
      };
      rec.start();
      speechRecRef.current = rec;
    } catch {
      // Optional live caption preview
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
      setLiveCaption("");
      setRecordSeconds(0);

      recorder.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunksRef.current.push(e.data);
      };

      recorder.onstop = async () => {
        if (recordTimerRef.current) {
          clearInterval(recordTimerRef.current);
          recordTimerRef.current = null;
        }
        try {
          speechRecRef.current?.stop();
        } catch {
          // Ignore stop errors
        }
        speechRecRef.current = null;

        const blob = new Blob(audioChunksRef.current, { type: "audio/webm" });
        stream.getTracks().forEach((track) => track.stop());
        setLiveCaption("");
        if (!blob.size) return;

        setBusy(true);
        setTurnError(null);
        const turnCtx = buildContext();
        try {
          let sess = await ensureSession();
          let res: VoiceTurnResponse;
          try {
            res = await voiceApi.submitAudioTurn(sess.id, blob, "voice.webm", token, turnCtx);
          } catch (firstErr) {
            if (!isSessionOwnershipOrStaleError(firstErr)) throw firstErr;
            sess = await ensureSession(true);
            res = await voiceApi.submitAudioTurn(sess.id, blob, "voice.webm", token, turnCtx);
          }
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
      startLiveCaptionPreview();
      setIsRecording(true);
      recordTimerRef.current = setInterval(() => {
        setRecordSeconds((s) => s + 1);
      }, 1000);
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
  const ctx = buildContext();

  const innerContent = (
    <div className={cn(compact ? "p-3 space-y-3" : "px-6 pb-6 space-y-4")}>
      {(profileError || turnError) && (
        <Inset className="p-2.5 border border-danger/40 bg-danger/10 text-xs text-danger">
          {profileError || turnError}
        </Inset>
      )}

      {/* Context & Preferences Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-pill border border-line bg-surface-2 font-mono text-ink-2">
            <Compass className="w-3 h-3 text-accent" />
            {ctx.case_number ? `Case ${ctx.case_number}` : ctx.current_route}
          </span>
          {!compact && session && (
            <span className="font-mono text-[10px] px-2 py-0.5 rounded-pill bg-surface-2 border border-line">
              {session.session_code}
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setAutoNavigate(!autoNavigate)}
            title="Automatically open allowed pages when you say 'Open ...'"
            className={cn(
              "inline-flex items-center gap-1 px-2 py-0.5 rounded-pill border text-[10px] font-semibold transition-colors cursor-pointer",
              autoNavigate
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-500"
                : "border-line bg-surface-2 text-ink-3"
            )}
          >
            <Navigation className="w-2.5 h-2.5" />
            <span>Auto-nav {autoNavigate ? "ON" : "OFF"}</span>
          </button>

          <button
            type="button"
            onClick={() => setSpeakResponses(!speakResponses)}
            title="Toggle spoken PII-masked TTS output"
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded-pill border border-line bg-surface-2 text-ink-2 hover:text-ink cursor-pointer"
          >
            {speakResponses ? <Volume2 className="w-3 h-3 text-accent" /> : <VolumeX className="w-3 h-3" />}
            <span>{speakResponses ? "TTS ON" : "Muted"}</span>
          </button>

          {turns.length > 0 && (
            <button
              type="button"
              onClick={resetSession}
              title="Start fresh voice session"
              className="p-1 rounded-pill border border-line bg-surface-2 text-ink-3 hover:text-ink cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" />
            </button>
          )}
        </div>
      </div>

      {!compact && profile?.permitted_tools && profile.permitted_tools.length > 0 && (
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

      {/* Quick Prompts + Language Picker */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-1.5">
          {prompts.slice(0, compact ? 3 : prompts.length).map((p) => (
            <button
              key={p}
              type="button"
              disabled={busy}
              onClick={() => handleSend(p)}
              className="text-[11px] px-2.5 py-1 rounded-pill border border-line bg-surface-2 hover:bg-surface-3 text-ink-2 transition-colors cursor-pointer"
            >
              {p}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-1 text-xs text-ink-3">
          <Globe className="w-3.5 h-3.5" />
          <select
            aria-label="Assistant language"
            value={language}
            onChange={(e) => setLanguage(e.target.value as VoiceLang)}
            className="bg-surface-2 border border-line rounded-control px-2 py-1 text-[11px] text-ink"
          >
            <option value="en">English (en-IN)</option>
            <option value="hi">Hindi (hi-IN)</option>
            <option value="hi-Latn">Hinglish</option>
          </select>
        </div>
      </div>

      {/* Live Recording Caption Strip */}
      {isRecording && (
        <Inset className="p-2.5 border border-danger/40 bg-danger/10 flex items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-2 min-w-0">
            <span className="w-2.5 h-2.5 rounded-full bg-danger animate-ping shrink-0" />
            <span className="font-mono font-semibold text-danger shrink-0">
              Listening 0:{String(recordSeconds).padStart(2, "0")}
            </span>
            {liveCaption && (
              <span className="text-ink-2 italic truncate">&ldquo;{liveCaption}&rdquo;</span>
            )}
          </div>
          <span className="text-[10px] text-ink-3 shrink-0">Tap Stop to send</span>
        </Inset>
      )}

      {/* Two-Sided Chat Bubbles */}
      {turns.length === 0 ? (
        <Inset className={cn("text-center text-xs text-ink-3", compact ? "py-6" : "py-8")}>
          Tap <strong className="text-ink">Speak</strong> or pick a quick prompt above—your assistant stays with you as you browse pages.
        </Inset>
      ) : (
        <div className={cn("space-y-3 overflow-y-auto pr-1", compact ? "max-h-60" : "max-h-80")}>
          {turns.map((t) => (
            <div key={t.turn_id} className="space-y-1.5">
              {t.user_transcript && (
                <div className="flex justify-end">
                  <div className="max-w-[85%] rounded-card bg-surface-3 px-3 py-2 text-xs text-ink">
                    {t.user_transcript}
                  </div>
                </div>
              )}
              <Inset className="p-3 space-y-2">
                <div className="flex items-center justify-between gap-2 text-[11px] text-ink-3">
                  <span>
                    Turn #{t.turn_number} · <strong className="text-ink">{t.intent_name}</strong> ({t.detected_language})
                    {t.stt_source && <span className="ml-1 font-mono">[{t.stt_source}]</span>}
                  </span>
                  {t.action && (
                    <Badge tone={t.action.status === "DENIED_RBAC" ? "danger" : t.action.status === "PENDING_CONFIRMATION" ? "peach" : "success"}>
                      {t.action.status}
                    </Badge>
                  )}
                </div>
                <p className="text-xs sm:text-sm text-ink leading-relaxed">{t.response_text}</p>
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
            </div>
          ))}
          <div ref={scrollBottomRef} />
        </div>
      )}

      {/* Non-Voice Confirmation Gate */}
      {pendingAction && (
        <Inset className="p-3 border border-accent/40 bg-accent/5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2.5">
          <div className="space-y-0.5">
            <div className="flex items-center gap-1.5 text-xs font-semibold text-ink">
              <Lock className="w-3.5 h-3.5 text-accent" />
              Explicit Confirmation ({pendingAction.tool_name})
            </div>
            <p className="text-[11px] text-ink-3">
              Consequential actions require an explicit UI button click.
            </p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <Button variant="primary" size="sm" disabled={busy} onClick={() => handleConfirm("CONFIRMED")}>
              <CheckCircle2 className="w-3.5 h-3.5 mr-1" />
              Confirm
            </Button>
            <Button variant="ghost" size="sm" disabled={busy} onClick={() => handleConfirm("REJECTED")}>
              <XCircle className="w-3.5 h-3.5 mr-1" />
              Reject
            </Button>
          </div>
        </Inset>
      )}

      {/* Mic + Input Bar */}
      <div className="flex gap-2">
        <Button
          type="button"
          size={compact ? "sm" : "md"}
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
          placeholder={compact ? "Speak or ask in EN/HI/Hinglish..." : "Ask your role assistant in English, Hindi, or Hinglish..."}
          className={cn(
            "flex-1 px-3 rounded-control border border-line bg-surface-2 text-ink placeholder:text-ink-3",
            compact ? "h-8 text-xs" : "h-10 text-sm"
          )}
        />
        <Button size={compact ? "sm" : "md"} variant="primary" disabled={busy || !inputText.trim()} onClick={() => handleSend()}>
          <Send className="w-3.5 h-3.5 mr-1" />
          Send
        </Button>
      </div>
    </div>
  );

  if (compact) {
    return <div className="flex-1 overflow-y-auto">{innerContent}</div>;
  }

  return (
    <Card>
      <CardHeader
        title={profile?.display_name || "DR-VIS Role-Aware Intelligence Assistant"}
        sub="Authenticated session-bound assistant enforcing backend RBAC, PII masking, and explicit non-voice confirmations"
        action={
          <Badge tone="accent">
            <ShieldCheck className="w-3.5 h-3.5 mr-1" />
            {profile?.assistant_profile || "SHARED_FOUNDATION"}
          </Badge>
        }
      />
      {innerContent}
    </Card>
  );
}

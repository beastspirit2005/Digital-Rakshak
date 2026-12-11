"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ShieldCheck, Navigation, Lock, Terminal } from "lucide-react";

import { PageHeader } from "@/components/ui/page-header";
import { Card, CardHeader, Inset } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Rise } from "@/components/ui/motion";
import { VoiceAssistantPanel } from "@/components/voice/VoiceAssistantPanel";
import { useAuthStore } from "@/lib/auth-store";
import { voiceApi } from "@/services/voiceApi";
import type { VoiceProfileInfo } from "@/types/voice";

export default function VoiceIntelligencePage() {
  const { token, user } = useAuthStore();
  const [profile, setProfile] = useState<VoiceProfileInfo | null>(null);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const res = await voiceApi.getProfile(token);
        if (active) setProfile(res);
      } catch {
        // Panel shows detailed error cleanly
      }
    })();
    return () => {
      active = false;
    };
  }, [token]);

  return (
    <div className="space-y-6 pt-2">
      <Rise>
        <PageHeader
          title="DR-VIS Voice Intelligence"
          sub="Role-scoped multilingual assistant (English, Hindi, Hinglish) enforcing backend RBAC, spoken PII masking, and non-voice action confirmations."
          actions={
            <Badge tone="accent">
              <ShieldCheck className="w-3.5 h-3.5 mr-1" />
              Role: {(user?.role || "citizen").toUpperCase()}
            </Badge>
          }
        />
      </Rise>

      <Rise index={1}>
        <VoiceAssistantPanel />
      </Rise>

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

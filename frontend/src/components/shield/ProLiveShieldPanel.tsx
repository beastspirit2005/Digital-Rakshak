"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import axios from "axios";
import {
  Activity,
  AlertTriangle,
  BellRing,
  Check,
  CheckCircle2,
  Copy,
  Eye,
  KeyRound,
  Loader2,
  Lock,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Users,
} from "lucide-react";

import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";

interface TrackerItem {
  name: string;
  category: string;
  risk: string;
  data_collected: string;
}

interface WebsiteAuditResult {
  url: string;
  final_url: string;
  domain: string;
  fetch_status: string;
  is_safe: boolean;
  safety_verdict: string;
  risk_level: string;
  https_enforced: boolean;
  privacy_score: number;
  tracking_risk: string;
  tracker_count: number;
  trackers_detected: TrackerItem[];
  external_form_hosts: string[];
  cookie_findings: {
    total_cookies: number;
    tracking_cookies: number;
    weak_cookie_flags: number;
  };
  advance_warnings: string[];
  audited_at: string;
}

interface WatchlistTarget {
  id: string;
  target_type: string;
  target_value: string;
  normalized_host?: string | null;
  label?: string | null;
  last_safety_verdict?: string | null;
  last_privacy_score?: number | null;
  last_tracker_count: number;
  last_checked_at?: string | null;
}

interface ShieldAlert {
  id: string;
  severity: string;
  alert_type: string;
  title: string;
  summary: string;
  is_acknowledged: boolean;
  created_at?: string | null;
}

interface CompanionTokenItem {
  id: string;
  label: string;
  token_prefix: string;
  last_used_at?: string | null;
}

interface FamilyMemberItem {
  id: string;
  member_email: string;
  relationship_label: string;
  linked: boolean;
}

interface ProLiveShieldPanelProps {
  token: string | null;
  hasAccess: boolean;
  viaFamily?: boolean;
  familyEligible?: boolean;
  watchlistLimit?: number;
  onRequestUpgrade: () => void;
}

const CATEGORY_LABELS: Record<string, string> = {
  ad_tech: "Ad-Tech & Cross-Site Retargeting",
  analytics: "Behavioral Analytics",
  session_replay_fingerprinting: "Session Replay & Fingerprinting",
};

export function ProLiveShieldPanel({
  token,
  hasAccess,
  viaFamily = false,
  familyEligible = false,
  watchlistLimit = 10,
  onRequestUpgrade,
}: ProLiveShieldPanelProps) {
  const pushToast = useToast();

  const [auditUrl, setAuditUrl] = useState("");
  const [auditing, setAuditing] = useState(false);
  const [auditResult, setAuditResult] = useState<WebsiteAuditResult | null>(null);

  const [targets, setTargets] = useState<WatchlistTarget[]>([]);
  const [alerts, setAlerts] = useState<ShieldAlert[]>([]);
  const [tokens, setTokens] = useState<CompanionTokenItem[]>([]);
  const [familyMembers, setFamilyMembers] = useState<FamilyMemberItem[]>([]);
  const [canManageFamily, setCanManageFamily] = useState(familyEligible);
  const [loadingPanel, setLoadingPanel] = useState(false);

  const [watchType, setWatchType] = useState<"website" | "brand_domain" | "upi" | "phone" | "email">("website");
  const [watchValue, setWatchValue] = useState("");
  const [addingWatch, setAddingWatch] = useState(false);
  const [checkingId, setCheckingId] = useState<string | null>(null);

  const [newTokenLabel, setNewTokenLabel] = useState("Chrome / Edge Browser Guard");
  const [createdToken, setCreatedToken] = useState<string | null>(null);
  const [creatingToken, setCreatingToken] = useState(false);
  const [copiedToken, setCopiedToken] = useState(false);

  const [familyEmail, setFamilyEmail] = useState("");
  const [familyRelation, setFamilyRelation] = useState("Parent / Senior");
  const [invitingFamily, setInvitingFamily] = useState(false);

  const authHeaders = useCallback(
    () => (token ? { Authorization: `Bearer ${token}` } : {}),
    [token]
  );

  const loadAll = useCallback(async () => {
    if (!token || !hasAccess) return;
    setLoadingPanel(true);
    try {
      const [wRes, aRes, tRes, fRes] = await Promise.all([
        axios.get(api("/pro-shield/watchlist"), { headers: authHeaders() }),
        axios.get(api("/pro-shield/alerts"), { headers: authHeaders() }),
        axios.get(api("/pro-shield/extension-token"), { headers: authHeaders() }),
        axios.get(api("/pro-shield/family"), { headers: authHeaders() }),
      ]);
      setTargets(wRes.data?.targets || []);
      setAlerts(aRes.data?.alerts || []);
      setTokens(tRes.data?.tokens || []);
      setFamilyMembers(fRes.data?.members || []);
      setCanManageFamily(Boolean(fRes.data?.eligible ?? familyEligible));
    } catch {
      // Initial soft failure handled cleanly
    } finally {
      setLoadingPanel(false);
    }
  }, [token, hasAccess, authHeaders, familyEligible]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  if (!hasAccess) {
    return (
      <Card className="p-6 md:p-8 border-amber-500/30 bg-gradient-to-br from-card via-card to-amber-500/5 space-y-5">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div className="space-y-2 max-w-2xl">
            <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-bold bg-amber-500/15 text-amber-500 border border-amber-500/30">
              <Lock className="w-3.5 h-3.5" /> PRO LIVE SHIELD FEATURE
            </div>
            <h2 className="text-xl font-bold text-foreground">
              Advance Website Safety, Data-Tracker Detection &amp; Live Monitoring
            </h2>
            <p className="text-sm text-muted-foreground leading-relaxed">
              Warn users in advance before loading phishing websites or aggressive ad-tech / session-replay trackers, monitor personal handles and trusted sites continuously, and pair our Chrome/Edge Browser Guard extension.
            </p>
          </div>
          <Button
            onClick={onRequestUpgrade}
            className="bg-gradient-to-r from-amber-500 to-orange-500 hover:from-amber-600 hover:to-orange-600 text-white font-semibold shadow-md"
          >
            <Sparkles className="w-4 h-4 mr-2" /> Upgrade to Unlock Pro Shield
          </Button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
          <div className="p-4 rounded-xl border border-border/60 bg-background/60 space-y-1.5">
            <div className="font-semibold text-foreground flex items-center gap-1.5">
              <Eye className="w-4 h-4 text-amber-500" /> Data-Tracker &amp; Privacy Score
            </div>
            <p className="text-muted-foreground">
              Inspects Meta Pixel, Google Ads, Hotjar, Fingerprinting SDKs, tracking cookies, and external form exfiltration.
            </p>
          </div>
          <div className="p-4 rounded-xl border border-border/60 bg-background/60 space-y-1.5">
            <div className="font-semibold text-foreground flex items-center gap-1.5">
              <BellRing className="w-4 h-4 text-emerald-500" /> Live Watchlist &amp; Alerts
            </div>
            <p className="text-muted-foreground">
              Monitor websites, UPI VPAs, phones, or emails for newly added trackers or impersonation risks.
            </p>
          </div>
          <div className="p-4 rounded-xl border border-border/60 bg-background/60 space-y-1.5">
            <div className="font-semibold text-foreground flex items-center gap-1.5">
              <Users className="w-4 h-4 text-sky-400" /> Family Shield + Browser Guard
            </div>
            <p className="text-muted-foreground">
              Share advance protection across up to 4 family members and get real-time browser banner warnings.
            </p>
          </div>
        </div>
      </Card>
    );
  }

  const handleRunAudit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!auditUrl.trim() || !token) return;
    setAuditing(true);
    try {
      const res = await axios.post(
        api("/pro-shield/website-audit"),
        { url: auditUrl.trim(), allow_live_fetch: true },
        { headers: authHeaders() }
      );
      setAuditResult(res.data);
      pushToast("success", "Website safety & data-tracker inspection completed.");
    } catch (err: unknown) {
      const msg = axios.isAxiosError(err) ? err.response?.data?.detail : null;
      pushToast("danger", msg || "Website inspection failed.");
    } finally {
      setAuditing(false);
    }
  };

  const handleAddWatchTarget = async (overrideUrl?: string) => {
    const val = (overrideUrl || watchValue).trim();
    if (!val || !token) return;
    setAddingWatch(true);
    try {
      await axios.post(
        api("/pro-shield/watchlist"),
        {
          target_type: overrideUrl ? "website" : watchType,
          target_value: val,
          check_interval_hours: 6,
        },
        { headers: authHeaders() }
      );
      if (!overrideUrl) setWatchValue("");
      pushToast("success", "Added target to Live Shield Watchlist.");
      await loadAll();
    } catch (err: unknown) {
      const msg = axios.isAxiosError(err) ? err.response?.data?.detail : null;
      pushToast("danger", msg || "Could not add target.");
    } finally {
      setAddingWatch(false);
    }
  };

  const handleCheckNow = async (targetId: string) => {
    if (!token) return;
    setCheckingId(targetId);
    try {
      const res = await axios.post(
        api(`/pro-shield/watchlist/${targetId}/check-now`),
        {},
        { headers: authHeaders() }
      );
      const count = res.data?.alerts_generated || 0;
      pushToast(
        count > 0 ? "warning" : "success",
        count > 0 ? `${count} new warning(s) recorded.` : "Target re-checked cleanly."
      );
      await loadAll();
    } catch {
      pushToast("danger", "Live re-check failed.");
    } finally {
      setCheckingId(null);
    }
  };

  const handleRemoveWatchTarget = async (targetId: string) => {
    if (!token) return;
    try {
      await axios.delete(api(`/pro-shield/watchlist/${targetId}`), {
        headers: authHeaders(),
      });
      await loadAll();
    } catch {
      pushToast("danger", "Failed to remove target.");
    }
  };

  const handleAckAlert = async (alertId: string) => {
    if (!token) return;
    try {
      await axios.post(api(`/pro-shield/alerts/${alertId}/ack`), {}, { headers: authHeaders() });
      setAlerts((prev) => prev.map((a) => (a.id === alertId ? { ...a, is_acknowledged: true } : a)));
    } catch {
      pushToast("danger", "Could not acknowledge alert.");
    }
  };

  const handleCreateCompanionToken = async () => {
    if (!token) return;
    setCreatingToken(true);
    try {
      const res = await axios.post(
        api("/pro-shield/extension-token"),
        { label: newTokenLabel.trim() || "Browser Guard Extension" },
        { headers: authHeaders() }
      );
      setCreatedToken(res.data?.plaintext_token || null);
      await loadAll();
    } catch {
      pushToast("danger", "Could not generate companion token.");
    } finally {
      setCreatingToken(false);
    }
  };

  const handleRevokeCompanionToken = async (id: string) => {
    if (!token) return;
    try {
      await axios.delete(api(`/pro-shield/extension-token/${id}`), {
        headers: authHeaders(),
      });
      await loadAll();
    } catch {
      pushToast("danger", "Failed to revoke token.");
    }
  };

  const handleInviteFamily = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!familyEmail.trim() || !token) return;
    setInvitingFamily(true);
    try {
      await axios.post(
        api("/pro-shield/family"),
        { member_email: familyEmail.trim(), relationship_label: familyRelation.trim() },
        { headers: authHeaders() }
      );
      setFamilyEmail("");
      pushToast("success", "Family member linked to Family Shield Circle.");
      await loadAll();
    } catch (err: unknown) {
      const msg = axios.isAxiosError(err) ? err.response?.data?.detail : null;
      pushToast("danger", msg || "Could not add family member.");
    } finally {
      setInvitingFamily(false);
    }
  };

  const handleRemoveFamily = async (id: string) => {
    if (!token) return;
    try {
      await axios.delete(api(`/pro-shield/family/${id}`), { headers: authHeaders() });
      await loadAll();
    } catch {
      pushToast("danger", "Could not remove family member.");
    }
  };

  return (
    <div className="space-y-6">
      {viaFamily && (
        <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-xs text-emerald-600 dark:text-emerald-400 flex items-center gap-2 font-medium">
          <Users className="w-4 h-4 shrink-0" />
          Protected via Family Shield Guardian Plan — you have full access to Website Safety, Tracker Shield, and Watchlist alerts.
        </div>
      )}

      {/* 1. Advance Website & Data-Tracker Auditor */}
      <Card className="p-6 border-border/60 space-y-4">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <div>
            <h2 className="text-lg font-bold text-foreground flex items-center gap-2">
              <Eye className="w-5 h-5 text-amber-500" /> Advance Website Safety &amp; Data-Tracker Inspector
            </h2>
            <p className="text-xs text-muted-foreground mt-0.5">
              Inspect any website before opening or signing in: detects phishing signals, ad-tech pixels, analytics SDKs, session replay, and unsafe cookies.
            </p>
          </div>
          <span className="text-[11px] font-semibold px-2.5 py-1 rounded-full bg-emerald-500/10 text-emerald-500 border border-emerald-500/20">
            SSRF-Protected Live Check
          </span>
        </div>

        <form onSubmit={handleRunAudit} className="flex flex-col sm:flex-row gap-3">
          <Input
            placeholder="https://example-shop.in or domain to audit..."
            value={auditUrl}
            onChange={(e) => setAuditUrl(e.target.value)}
            className="flex-1 h-11 text-sm"
          />
          <Button type="submit" disabled={auditing || !auditUrl.trim()} className="h-11 px-5 text-sm font-semibold">
            {auditing ? (
              <>
                <Loader2 className="w-4 h-4 mr-2 animate-spin" /> Inspecting...
              </>
            ) : (
              "Inspect Website & Trackers"
            )}
          </Button>
        </form>

        {auditResult && (
          <div className="p-4 rounded-xl border border-border/70 bg-muted/20 space-y-4">
            <div className="flex items-start justify-between gap-3 flex-wrap">
              <div className="flex items-center gap-3">
                {auditResult.is_safe ? (
                  <ShieldCheck className="w-8 h-8 text-emerald-500 shrink-0" />
                ) : (
                  <ShieldAlert className="w-8 h-8 text-rose-500 shrink-0" />
                )}
                <div>
                  <div className="font-bold text-base text-foreground flex items-center gap-2 flex-wrap">
                    <span>{auditResult.domain}</span>
                    <span
                      className={cn(
                        "text-[10px] font-bold px-2 py-0.5 rounded uppercase border",
                        auditResult.is_safe
                          ? "bg-emerald-500/10 text-emerald-500 border-emerald-500/30"
                          : "bg-rose-500/10 text-rose-500 border-rose-500/30"
                      )}
                    >
                      {auditResult.safety_verdict.replace(/_/g, " ")}
                    </span>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    Privacy Score: <strong>{auditResult.privacy_score}/100</strong> • Tracking Risk:{" "}
                    <strong>{auditResult.tracking_risk}</strong> • Trackers: <strong>{auditResult.tracker_count}</strong> •{" "}
                    {auditResult.https_enforced ? "HTTPS Enabled" : "No HTTPS"}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 flex-wrap">
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={addingWatch}
                  onClick={() => handleAddWatchTarget(auditResult.url)}
                  className="text-xs"
                >
                  <Plus className="w-3.5 h-3.5 mr-1" /> Pin to Watchlist
                </Button>
                {!auditResult.is_safe && (
                  <Link
                    href={`/report?prefill=${encodeURIComponent(
                      `Suspicious or unsafe website flagged by Live Shield: ${auditResult.url} (Verdict: ${auditResult.safety_verdict}, Privacy Score: ${auditResult.privacy_score}/100).`
                    )}`}
                  >
                    <Button size="sm" className="text-xs bg-rose-600 hover:bg-rose-700 text-white">
                      Report This Site
                    </Button>
                  </Link>
                )}
              </div>
            </div>

            {auditResult.advance_warnings.length > 0 && (
              <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/20 space-y-1 text-xs">
                <div className="font-bold text-amber-600 dark:text-amber-400">Advance Warnings:</div>
                <ul className="list-disc list-inside space-y-1 text-foreground/90">
                  {auditResult.advance_warnings.map((w, idx) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              </div>
            )}

            {auditResult.trackers_detected.length > 0 ? (
              <div className="space-y-2">
                <div className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                  Data-Tracking Scripts &amp; SDKs Detected ({auditResult.tracker_count})
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                  {auditResult.trackers_detected.map((tr) => (
                    <div key={tr.name} className="p-3 rounded-lg bg-background/80 border border-border/60 space-y-1 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-foreground">{tr.name}</span>
                        <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-muted text-muted-foreground">
                          {tr.risk}
                        </span>
                      </div>
                      <div className="text-[11px] text-amber-600 dark:text-amber-400 font-medium">
                        {CATEGORY_LABELS[tr.category] || tr.category}
                      </div>
                      <p className="text-[11px] text-muted-foreground">{tr.data_collected}</p>
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <p className="text-xs text-emerald-500 flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4" /> No known third-party tracking pixels or session-replay SDKs found.
              </p>
            )}
          </div>
        )}
      </Card>

      {/* 2. Live Watchlist & Warning Feed Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Watchlist Manager */}
        <Card className="lg:col-span-7 p-6 border-border/60 space-y-4">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <h3 className="font-bold text-base flex items-center gap-2">
              <Activity className="w-4 h-4 text-primary" /> Live Watchlist &amp; Exposure Monitor ({targets.length}/{watchlistLimit})
            </h3>
            <Button size="sm" variant="secondary" onClick={loadAll} disabled={loadingPanel} className="text-xs h-8">
              <RefreshCw className={cn("w-3.5 h-3.5 mr-1", loadingPanel && "animate-spin")} /> Refresh
            </Button>
          </div>

          <div className="flex flex-col sm:flex-row gap-2">
            <select
              value={watchType}
              onChange={(e) => setWatchType(e.target.value as any)}
              className="h-9 px-2.5 rounded-lg border border-border bg-background text-xs font-medium"
            >
              <option value="website">Website</option>
              <option value="brand_domain">Brand Lookalike</option>
              <option value="upi">Personal UPI</option>
              <option value="phone">Phone</option>
              <option value="email">Email</option>
            </select>
            <Input
              placeholder={watchType === "website" ? "https://yourbank.co.in" : "Enter handle, domain, or email..."}
              value={watchValue}
              onChange={(e) => setWatchValue(e.target.value)}
              className="flex-1 h-9 text-xs"
            />
            <Button size="sm" onClick={() => handleAddWatchTarget()} disabled={addingWatch || !watchValue.trim()} className="h-9 text-xs">
              {addingWatch ? "Adding..." : "Monitor"}
            </Button>
          </div>

          {targets.length === 0 ? (
            <div className="p-6 text-center text-xs text-muted-foreground border border-dashed border-border/60 rounded-xl">
              No monitored sites or handles yet. Add a shopping/banking site or your personal UPI/email above.
            </div>
          ) : (
            <div className="space-y-2.5 max-h-80 overflow-y-auto pr-1">
              {targets.map((t) => (
                <div key={t.id} className="p-3 rounded-xl border border-border/60 bg-background/70 flex items-center justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-[10px] font-bold uppercase px-1.5 py-0.5 rounded bg-muted text-muted-foreground">
                        {t.target_type}
                      </span>
                      <span className="text-xs font-semibold text-foreground truncate">{t.label || t.target_value}</span>
                      {t.last_safety_verdict && (
                        <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-primary/10 text-primary">
                          {t.last_safety_verdict}
                        </span>
                      )}
                    </div>
                    <p className="text-[11px] text-muted-foreground mt-1">
                      Privacy Score: {t.last_privacy_score ?? "—"}/100 • Trackers/Matches: {t.last_tracker_count}
                    </p>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => handleCheckNow(t.id)}
                      disabled={checkingId === t.id}
                      className="h-7 px-2.5 text-[11px]"
                    >
                      {checkingId === t.id ? <Loader2 className="w-3 h-3 animate-spin" /> : "Check Now"}
                    </Button>
                    <button
                      onClick={() => handleRemoveWatchTarget(t.id)}
                      className="p-1.5 text-muted-foreground hover:text-rose-500"
                      title="Stop monitoring"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Card>

        {/* Live Warning Feed */}
        <Card className="lg:col-span-5 p-6 border-border/60 space-y-4">
          <h3 className="font-bold text-base flex items-center gap-2">
            <BellRing className="w-4 h-4 text-amber-500" /> Live Advance Warnings ({alerts.filter((a) => !a.is_acknowledged).length} unread)
          </h3>

          {alerts.length === 0 ? (
            <div className="p-6 text-center text-xs text-muted-foreground border border-dashed border-border/60 rounded-xl">
              No warnings triggered. Alerts appear here whenever a monitored site turns unsafe or adds invasive trackers.
            </div>
          ) : (
            <div className="space-y-2.5 max-h-80 overflow-y-auto pr-1">
              {alerts.map((al) => (
                <div
                  key={al.id}
                  className={cn(
                    "p-3 rounded-xl border text-xs space-y-1.5",
                    al.is_acknowledged
                      ? "border-border/50 bg-background/50 opacity-75"
                      : al.severity === "CRITICAL"
                      ? "border-rose-500/40 bg-rose-500/10"
                      : "border-amber-500/40 bg-amber-500/10"
                  )}
                >
                  <div className="flex items-start justify-between gap-2">
                    <span className="font-bold text-foreground">{al.title}</span>
                    {!al.is_acknowledged && (
                      <button
                        onClick={() => handleAckAlert(al.id)}
                        className="text-[10px] font-semibold px-2 py-0.5 rounded bg-background/80 border border-border hover:bg-muted shrink-0"
                      >
                        Acknowledge
                      </button>
                    )}
                  </div>
                  <p className="text-muted-foreground leading-relaxed">{al.summary}</p>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* 3. Browser Guard Pairing + Family Shield Circle */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card className="p-6 border-border/60 space-y-4">
          <div>
            <h3 className="font-bold text-base flex items-center gap-2">
              <KeyRound className="w-4 h-4 text-primary" /> Chrome / Edge Browser Guard Pairing
            </h3>
            <p className="text-xs text-muted-foreground mt-0.5">
              Pair <code className="text-[11px]">extensions/rakshak-browser-guard</code> with a scoped read-only token (checks domain only; never sends query paths or passwords).
            </p>
          </div>

          <div className="flex gap-2">
            <Input
              value={newTokenLabel}
              onChange={(e) => setNewTokenLabel(e.target.value)}
              placeholder="Extension label"
              className="h-9 text-xs flex-1"
            />
            <Button size="sm" onClick={handleCreateCompanionToken} disabled={creatingToken} className="h-9 text-xs">
              {creatingToken ? "Generating..." : "Create Token"}
            </Button>
          </div>

          {createdToken && (
            <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 space-y-2 text-xs">
              <div className="font-semibold text-amber-500 flex items-center gap-1.5">
                <AlertTriangle className="w-3.5 h-3.5" /> Copy this token now (shown once):
              </div>
              <div className="flex items-center gap-2">
                <Input value={createdToken} readOnly className="font-mono text-[11px] h-8" />
                <Button
                  size="sm"
                  onClick={() => {
                    navigator.clipboard.writeText(createdToken);
                    setCopiedToken(true);
                    setTimeout(() => setCopiedToken(false), 1800);
                  }}
                  className="h-8 px-2.5"
                >
                  {copiedToken ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
                </Button>
              </div>
            </div>
          )}

          {tokens.length > 0 && (
            <div className="space-y-1.5">
              {tokens.map((tok) => (
                <div key={tok.id} className="flex items-center justify-between text-xs p-2.5 rounded-lg bg-muted/30 border border-border/50">
                  <div>
                    <span className="font-medium text-foreground">{tok.label}</span>
                    <span className="ml-2 font-mono text-[11px] text-muted-foreground">{tok.token_prefix}...</span>
                  </div>
                  <button onClick={() => handleRevokeCompanionToken(tok.id)} className="text-rose-500 text-[11px] font-semibold hover:underline">
                    Revoke
                  </button>
                </div>
              ))}
            </div>
          )}
        </Card>

        <Card className="p-6 border-border/60 space-y-4">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="font-bold text-base flex items-center gap-2">
                <Users className="w-4 h-4 text-sky-400" /> Family Shield Guardian Circle
              </h3>
              <p className="text-xs text-muted-foreground mt-0.5">
                Share advance warnings and mirror critical scam alerts for up to 4 family members.
              </p>
            </div>
            <span className="text-[11px] font-mono text-muted-foreground">{familyMembers.length}/4 seats</span>
          </div>

          {!canManageFamily ? (
            <div className="p-4 rounded-xl bg-muted/30 border border-border/60 text-xs text-muted-foreground space-y-2">
              <p>
                Upgrade to <strong>Family Shield (₹249/mo)</strong> or <strong>Pro Annual</strong> to add up to 4 family members and receive critical alert mirroring.
              </p>
              <Button size="sm" variant="secondary" onClick={onRequestUpgrade} className="text-xs">
                View Family Shield Plans
              </Button>
            </div>
          ) : (
            <>
              <form onSubmit={handleInviteFamily} className="flex flex-col sm:flex-row gap-2">
                <Input
                  type="email"
                  placeholder="parent@example.com"
                  value={familyEmail}
                  onChange={(e) => setFamilyEmail(e.target.value)}
                  className="flex-1 h-9 text-xs"
                />
                <Input
                  placeholder="Relationship"
                  value={familyRelation}
                  onChange={(e) => setFamilyRelation(e.target.value)}
                  className="sm:w-36 h-9 text-xs"
                />
                <Button size="sm" type="submit" disabled={invitingFamily || !familyEmail.trim()} className="h-9 text-xs">
                  {invitingFamily ? "Linking..." : "Add Seat"}
                </Button>
              </form>

              {familyMembers.length > 0 && (
                <div className="space-y-1.5">
                  {familyMembers.map((fm) => (
                    <div key={fm.id} className="flex items-center justify-between text-xs p-2.5 rounded-lg bg-muted/30 border border-border/50">
                      <div>
                        <span className="font-medium text-foreground">{fm.member_email}</span>
                        <span className="ml-2 text-[11px] text-muted-foreground">({fm.relationship_label})</span>
                      </div>
                      <button onClick={() => handleRemoveFamily(fm.id)} className="text-rose-500 text-[11px] font-semibold hover:underline">
                        Remove
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
        </Card>
      </div>
    </div>
  );
}

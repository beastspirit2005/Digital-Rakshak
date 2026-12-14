"use client";

import React, { useCallback, useEffect, useState } from "react";
import axios from "axios";
import {
  Activity,
  BellRing,
  Check,
  Code2,
  Copy,
  Download,
  Eye,
  Loader2,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from "lucide-react";

import { api } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";

interface B2BShieldPanelProps {
  token: string | null;
  activeApiKey: string;
  onQuotaUpdated?: () => void;
}

export function B2BShieldPanel({ token, activeApiKey, onQuotaUpdated }: B2BShieldPanelProps) {
  const pushToast = useToast();

  const [testUrl, setTestUrl] = useState("https://example.com");
  const [auditing, setAuditing] = useState(false);
  const [auditOutput, setAuditOutput] = useState<any>(null);

  const [indicatorType, setIndicatorType] = useState<"upi" | "phone" | "url">("upi");
  const [indicatorVal, setIndicatorVal] = useState("");
  const [checkingRisk, setCheckingRisk] = useState(false);
  const [riskOutput, setRiskOutput] = useState<any>(null);

  const [targets, setTargets] = useState<any[]>([]);
  const [alerts, setAlerts] = useState<any[]>([]);
  const [quotaLimit, setQuotaLimit] = useState<number>(25);

  const [newTargetType, setNewTargetType] = useState<"brand_domain" | "website" | "upi">("brand_domain");
  const [newTargetVal, setNewTargetVal] = useState("");
  const [webhookUrl, setWebhookUrl] = useState("");
  const [addingWatch, setAddingWatch] = useState(false);

  const [snippetLang, setSnippetLang] = useState<"curl" | "python" | "node">("curl");
  const [copiedCode, setCopiedCode] = useState(false);

  const buildHeaders = useCallback(() => {
    const h: Record<string, string> = {};
    if (activeApiKey.trim()) h["x-api-key"] = activeApiKey.trim();
    if (token) h["Authorization"] = `Bearer ${token}`;
    return h;
  }, [activeApiKey, token]);

  const loadShieldState = useCallback(async () => {
    if (!token && !activeApiKey.trim()) return;
    try {
      const [wRes, aRes] = await Promise.all([
        axios.get(api("/b2b/shield/watchlist"), { headers: buildHeaders() }),
        axios.get(api("/b2b/shield/alerts"), { headers: buildHeaders() }),
      ]);
      setTargets(wRes.data?.targets || []);
      setQuotaLimit(wRes.data?.quota_limit || 25);
      setAlerts(aRes.data?.alerts || []);
    } catch {
      // Missing scope or unlinked key handled softly
    }
  }, [token, activeApiKey, buildHeaders]);

  useEffect(() => {
    loadShieldState();
  }, [loadShieldState]);

  const handleRunWebsiteAudit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!testUrl.trim()) return;
    setAuditing(true);
    try {
      const res = await axios.post(
        api("/b2b/shield/website-audit"),
        { url: testUrl.trim(), allow_live_fetch: true },
        { headers: buildHeaders() }
      );
      setAuditOutput(res.data?.audit || res.data);
      pushToast("success", "B2B Website & Tracker Audit completed.");
      onQuotaUpdated?.();
    } catch (err: unknown) {
      const msg = axios.isAxiosError(err) ? err.response?.data?.detail : null;
      pushToast("danger", msg || "Audit failed (verify API key includes 'shield:scan').");
    } finally {
      setAuditing(false);
    }
  };

  const handleCheckIndicatorRisk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!indicatorVal.trim()) return;
    setCheckingRisk(true);
    try {
      const res = await axios.post(
        api("/b2b/shield/indicator-risk"),
        { indicator_type: indicatorType, value: indicatorVal.trim() },
        { headers: buildHeaders() }
      );
      setRiskOutput(res.data);
      onQuotaUpdated?.();
    } catch (err: unknown) {
      const msg = axios.isAxiosError(err) ? err.response?.data?.detail : null;
      pushToast("danger", msg || "Indicator risk check failed.");
    } finally {
      setCheckingRisk(false);
    }
  };

  const handleAddB2BTarget = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTargetVal.trim()) return;
    setAddingWatch(true);
    try {
      await axios.post(
        api("/b2b/shield/watchlist"),
        {
          target_type: newTargetType,
          target_value: newTargetVal.trim(),
          webhook_url: webhookUrl.trim() || undefined,
          check_interval_hours: 6,
        },
        { headers: buildHeaders() }
      );
      setNewTargetVal("");
      setWebhookUrl("");
      pushToast("success", "Added target to Organization Watchlist.");
      await loadShieldState();
    } catch (err: unknown) {
      const msg = axios.isAxiosError(err) ? err.response?.data?.detail : null;
      pushToast("danger", msg || "Could not add target.");
    } finally {
      setAddingWatch(false);
    }
  };

  const handleCheckNow = async (id: string) => {
    try {
      await axios.post(api(`/b2b/shield/watchlist/${id}/check-now`), {}, { headers: buildHeaders() });
      pushToast("success", "Organization target re-checked.");
      await loadShieldState();
    } catch {
      pushToast("danger", "Re-check failed.");
    }
  };

  const handleRemoveTarget = async (id: string) => {
    try {
      await axios.delete(api(`/b2b/shield/watchlist/${id}`), { headers: buildHeaders() });
      await loadShieldState();
    } catch {
      pushToast("danger", "Could not delete target.");
    }
  };

  const handleExportAlerts = async (fmt: "stix" | "csv") => {
    try {
      const res = await axios.get(api(`/b2b/shield/alerts/export?format=${fmt}`), {
        headers: buildHeaders(),
        responseType: fmt === "csv" ? "blob" : "json",
      });
      const blob =
        fmt === "csv"
          ? res.data
          : new Blob([JSON.stringify(res.data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = fmt === "csv" ? "rakshak_b2b_shield_alerts.csv" : "rakshak_b2b_shield_stix.json";
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      pushToast("danger", "Failed to export alerts.");
    }
  };

  const snippetText =
    snippetLang === "curl"
      ? `curl -X POST "https://rakshak-backend.vercel.app/api/v1/b2b/shield/website-audit" \\
  -H "Content-Type: application/json" \\
  -H "x-api-key: YOUR_DR_LIVE_KEY" \\
  -d '{"url": "https://merchant-checkout-portal.example"}'`
      : snippetLang === "python"
      ? `import requests

res = requests.post(
    "https://rakshak-backend.vercel.app/api/v1/b2b/shield/website-audit",
    headers={"x-api-key": "YOUR_DR_LIVE_KEY"},
    json={"url": "https://merchant-checkout-portal.example"},
    timeout=10,
)
print(res.json()["audit"])`
      : `const res = await fetch(
  "https://rakshak-backend.vercel.app/api/v1/b2b/shield/preflight-check",
  {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "x-api-key": "YOUR_DR_LIVE_KEY",
    },
    body: JSON.stringify({ url_or_domain: "https://merchant-checkout-portal.example" }),
  }
);
console.log(await res.json());`;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Interactive Website & Tracker Audit Tester */}
        <Card className="p-6 border-border/60 space-y-4">
          <h3 className="font-bold text-base flex items-center gap-2">
            <Eye className="w-4 h-4 text-amber-500" /> B2B Website Safety &amp; Tracker Audit Tester
          </h3>
          <form onSubmit={handleRunWebsiteAudit} className="flex gap-2">
            <Input
              value={testUrl}
              onChange={(e) => setTestUrl(e.target.value)}
              placeholder="https://external-partner-or-link.com"
              className="flex-1 h-9 text-xs font-mono"
            />
            <Button type="submit" disabled={auditing || !testUrl.trim()} className="h-9 text-xs">
              {auditing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : "Test API"}
            </Button>
          </form>

          {auditOutput && (
            <div className="p-3.5 rounded-xl bg-muted/30 border border-border/60 text-xs space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-bold flex items-center gap-1.5">
                  {auditOutput.is_safe ? (
                    <ShieldCheck className="w-4 h-4 text-emerald-500" />
                  ) : (
                    <ShieldAlert className="w-4 h-4 text-rose-500" />
                  )}
                  {auditOutput.domain}
                </span>
                <span className="font-mono font-bold">{auditOutput.safety_verdict}</span>
              </div>
              <div className="text-muted-foreground">
                Privacy Score: <strong>{auditOutput.privacy_score}/100</strong> • Trackers:{" "}
                <strong>{auditOutput.tracker_count}</strong> ({auditOutput.tracking_risk})
              </div>
              {Array.isArray(auditOutput.advance_warnings) && auditOutput.advance_warnings.length > 0 && (
                <ul className="list-disc list-inside text-[11px] text-amber-600 dark:text-amber-400">
                  {auditOutput.advance_warnings.map((w: string, idx: number) => (
                    <li key={idx}>{w}</li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </Card>

        {/* Pre-Payout UPI / Phone Risk Lookup */}
        <Card className="p-6 border-border/60 space-y-4">
          <h3 className="font-bold text-base flex items-center gap-2">
            <Activity className="w-4 h-4 text-primary" /> Pre-Payout UPI &amp; Indicator Risk API
          </h3>
          <form onSubmit={handleCheckIndicatorRisk} className="flex gap-2">
            <select
              value={indicatorType}
              onChange={(e) => setIndicatorType(e.target.value as any)}
              className="h-9 px-2.5 rounded-lg border border-border bg-background text-xs font-medium"
            >
              <option value="upi">UPI ID</option>
              <option value="phone">Phone</option>
              <option value="url">URL</option>
            </select>
            <Input
              value={indicatorVal}
              onChange={(e) => setIndicatorVal(e.target.value)}
              placeholder="merchant.refund@okicici or +91..."
              className="flex-1 h-9 text-xs"
            />
            <Button type="submit" disabled={checkingRisk || !indicatorVal.trim()} className="h-9 text-xs">
              {checkingRisk ? "Checking..." : "Score"}
            </Button>
          </form>

          {riskOutput && (
            <div className="p-3.5 rounded-xl bg-muted/30 border border-border/60 text-xs space-y-1">
              <div className="flex items-center justify-between font-bold">
                <span>Status: {riskOutput.indicator_status}</span>
                <span>Risk: {riskOutput.risk_level}</span>
              </div>
              <p className="text-muted-foreground">{riskOutput.summary}</p>
              <p className="text-[11px] font-mono text-muted-foreground">
                Anonymized Complaint Mentions: {riskOutput.anonymized_case_mentions}
              </p>
            </div>
          )}
        </Card>
      </div>

      {/* Org Brand/Website Watchlist + Signed Webhooks */}
      <Card className="p-6 border-border/60 space-y-4">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <h3 className="font-bold text-base flex items-center gap-2">
            <BellRing className="w-4 h-4 text-amber-500" /> Organization Brand Lookalike &amp; Website Watchlist ({targets.length}/{quotaLimit})
          </h3>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="secondary" onClick={() => handleExportAlerts("stix")} className="h-8 text-xs">
              <Download className="w-3.5 h-3.5 mr-1" /> Export STIX 2.1
            </Button>
            <Button size="sm" variant="secondary" onClick={() => handleExportAlerts("csv")} className="h-8 text-xs">
              <Download className="w-3.5 h-3.5 mr-1" /> Export CSV
            </Button>
            <Button size="sm" variant="secondary" onClick={loadShieldState} className="h-8 text-xs">
              <RefreshCw className="w-3.5 h-3.5" />
            </Button>
          </div>
        </div>

        <form onSubmit={handleAddB2BTarget} className="grid grid-cols-1 md:grid-cols-12 gap-2">
          <select
            value={newTargetType}
            onChange={(e) => setNewTargetType(e.target.value as any)}
            className="md:col-span-2 h-9 px-2.5 rounded-lg border border-border bg-background text-xs font-medium"
          >
            <option value="brand_domain">Brand Lookalike</option>
            <option value="website">Website</option>
            <option value="upi">UPI Handle</option>
          </select>
          <Input
            placeholder="https://yourcompany.in"
            value={newTargetVal}
            onChange={(e) => setNewTargetVal(e.target.value)}
            className="md:col-span-4 h-9 text-xs"
          />
          <Input
            placeholder="Optional webhook URL (HTTPS)"
            value={webhookUrl}
            onChange={(e) => setWebhookUrl(e.target.value)}
            className="md:col-span-4 h-9 text-xs font-mono"
          />
          <Button type="submit" disabled={addingWatch || !newTargetVal.trim()} className="md:col-span-2 h-9 text-xs">
            <Plus className="w-3.5 h-3.5 mr-1" /> Watch
          </Button>
        </form>

        {targets.length > 0 && (
          <div className="space-y-2">
            {targets.map((t) => (
              <div key={t.id} className="p-3 rounded-xl border border-border/60 bg-background/70 flex items-center justify-between gap-2 text-xs">
                <div>
                  <span className="font-bold mr-2 uppercase text-[10px] px-1.5 py-0.5 rounded bg-muted">{t.target_type}</span>
                  <span className="font-mono font-semibold">{t.target_value}</span>
                  <span className="ml-2 text-muted-foreground">
                    Verdict: {t.last_safety_verdict || "PENDING"} • Score: {t.last_privacy_score ?? "—"}/100
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <Button size="sm" variant="secondary" onClick={() => handleCheckNow(t.id)} className="h-7 text-[11px]">
                    Check Now
                  </Button>
                  <button onClick={() => handleRemoveTarget(t.id)} className="text-rose-500 p-1">
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        {alerts.length > 0 && (
          <div className="pt-2 border-t border-border/50 space-y-2">
            <div className="text-xs font-semibold text-muted-foreground uppercase">Recent Org Shield Alerts</div>
            {alerts.slice(0, 5).map((a) => (
              <div key={a.id} className="p-2.5 rounded-lg bg-amber-500/10 border border-amber-500/20 text-xs">
                <div className="font-bold text-foreground">{a.title}</div>
                <div className="text-muted-foreground">{a.summary}</div>
              </div>
            ))}
          </div>
        )}
      </Card>

      {/* SDK Quickstart Snippets */}
      <Card className="p-6 border-border/60 space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="font-bold text-sm flex items-center gap-2">
            <Code2 className="w-4 h-4 text-primary" /> Website &amp; Tracker Shield SDK Snippets
          </h3>
          <div className="flex gap-1.5">
            {(["curl", "python", "node"] as const).map((lang) => (
              <button
                key={lang}
                onClick={() => setSnippetLang(lang)}
                className={`px-2.5 py-1 rounded text-xs font-mono ${
                  snippetLang === lang ? "bg-primary text-white" : "bg-muted text-muted-foreground"
                }`}
              >
                {lang}
              </button>
            ))}
          </div>
        </div>
        <div className="relative">
          <pre className="p-4 rounded-xl bg-slate-950 text-slate-100 text-xs overflow-x-auto font-mono">
            {snippetText}
          </pre>
          <Button
            size="sm"
            variant="secondary"
            onClick={() => {
              navigator.clipboard.writeText(snippetText);
              setCopiedCode(true);
              setTimeout(() => setCopiedCode(false), 1800);
            }}
            className="absolute top-3 right-3 h-7 text-[11px]"
          >
            {copiedCode ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
          </Button>
        </div>
      </Card>
    </div>
  );
}

"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ArrowLeft,
  Activity,
  ShieldCheck,
  RotateCw,
  Clock,
  Layers,
  Terminal,
  AlertTriangle,
  CheckCircle2,
} from "lucide-react";

import { guardianApi } from "@/services/guardianApi";
import { IncidentDetail } from "@/types/guardian";
import { HashChainVisualizer } from "@/components/guardian/HashChainVisualizer";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export default function GuardianIncidentDetailPage() {
  const params = useParams();
  const incidentId = params?.id as string;

  const [incident, setIncident] = useState<IncidentDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchDetail = async () => {
    if (!incidentId) return;
    setLoading(true);
    setError(null);
    try {
      const data = await guardianApi.getIncidentDetail(incidentId);
      setIncident(data);
    } catch (err: any) {
      setError(err?.response?.data?.detail || "Failed to load incident detail");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchDetail();
  }, [incidentId]);

  if (loading) {
    return (
      <div className="max-w-5xl mx-auto p-8 text-center text-sm text-muted-foreground animate-pulse">
        Loading incident details and cryptographic timeline...
      </div>
    );
  }

  if (error || !incident) {
    return (
      <div className="max-w-5xl mx-auto p-8 text-center space-y-4">
        <p className="text-rose-400 font-semibold">{error || "Incident not found"}</p>
        <Link href="/admin/guardian/incidents">
          <Button variant="secondary" size="sm">
            Back to Registry
          </Button>
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-6 max-w-5xl mx-auto p-4 sm:p-6 lg:p-8">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Link href="/admin/guardian/incidents">
            <Button variant="secondary" size="sm" className="h-9 w-9 p-0 rounded-xl">
              <ArrowLeft className="h-4 w-4" />
            </Button>
          </Link>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-mono text-xs font-bold px-2 py-0.5 rounded bg-primary/20 text-primary">
                #{incident.incident_number}
              </span>
              <span className="font-bold text-lg sm:text-xl">{incident.title}</span>
            </div>
            <p className="text-xs text-muted-foreground mt-0.5">
              Detected on {new Date(incident.detected_at).toLocaleString()}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Button variant="secondary" size="sm" onClick={fetchDetail} className="flex items-center gap-1.5">
            <RotateCw className="h-4 w-4" />
            <span>Refresh</span>
          </Button>
        </div>
      </div>

      {/* Incident Metadata Overview */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        <div className="p-4 rounded-xl border border-border bg-card/60 backdrop-blur-sm">
          <span className="text-[11px] text-muted-foreground block mb-1">Severity</span>
          <span className="font-bold font-mono text-base text-amber-400">{incident.severity}</span>
        </div>
        <div className="p-4 rounded-xl border border-border bg-card/60 backdrop-blur-sm">
          <span className="text-[11px] text-muted-foreground block mb-1">Status</span>
          <span className="font-bold font-mono text-base text-foreground">{incident.status}</span>
        </div>
        <div className="p-4 rounded-xl border border-border bg-card/60 backdrop-blur-sm">
          <span className="text-[11px] text-muted-foreground block mb-1">Confidence</span>
          <span className="font-bold font-mono text-base text-emerald-400">
            {Math.round(incident.confidence_score * 100)}%
          </span>
        </div>
        <div className="p-4 rounded-xl border border-border bg-card/60 backdrop-blur-sm">
          <span className="text-[11px] text-muted-foreground block mb-1">Source Engine</span>
          <span className="font-semibold text-sm capitalize text-foreground">
            {incident.source_engine || "GuardianCore"}
          </span>
        </div>
      </div>

      {/* Root Cause & Impact */}
      <div className="p-5 rounded-xl border border-border bg-card/60 space-y-3">
        <h3 className="font-bold text-sm flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 text-amber-400" />
          <span>Root Cause Hypothesis & Impact Analysis</span>
        </h3>
        <p className="text-xs text-muted-foreground leading-relaxed">
          {incident.root_cause_hypothesis || incident.description || "No specific hypothesis recorded."}
        </p>

        <div className="pt-3 border-t border-border/40 grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <div>
            <span className="font-semibold text-muted-foreground block mb-1">Affected Subsystems:</span>
            <div className="flex flex-wrap gap-1.5">
              {incident.affected_subsystems?.map((sub) => (
                <span key={sub} className="px-2 py-0.5 rounded bg-muted font-mono text-[11px]">
                  {sub}
                </span>
              ))}
            </div>
          </div>
          <div>
            <span className="font-semibold text-muted-foreground block mb-1">Affected Workflows:</span>
            <div className="flex flex-wrap gap-1.5">
              {incident.affected_workflows?.map((wf) => (
                <span key={wf} className="px-2 py-0.5 rounded bg-muted/80 text-muted-foreground text-[11px]">
                  {wf}
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Cryptographic SHA-256 Audit Trail */}
      <div className="p-6 rounded-xl border border-border bg-card/60 backdrop-blur-sm">
        <HashChainVisualizer timeline={incident.timeline || []} />
      </div>
    </div>
  );
}

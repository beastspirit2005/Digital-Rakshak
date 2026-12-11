"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertOctagon,
  Search,
  Filter,
  RotateCw,
  Plus,
  ArrowLeft,
  ChevronRight,
} from "lucide-react";

import { guardianApi } from "@/services/guardianApi";
import { IncidentSummary } from "@/types/guardian";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export default function GuardianIncidentsPage() {
  const [incidents, setIncidents] = useState<IncidentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [severityFilter, setSeverityFilter] = useState<string>("");
  const [statusFilter, setStatusFilter] = useState<string>("");

  const fetchIncidents = async () => {
    setLoading(true);
    try {
      const data = await guardianApi.getIncidents({
        severity: severityFilter || undefined,
        status: statusFilter || undefined,
        limit: 100,
      });
      setIncidents(data);
    } catch (err) {
      console.error("Failed to load incidents:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchIncidents();
  }, [severityFilter, statusFilter]);

  const severityBadge = {
    P0: "bg-rose-500/20 text-rose-400 border-rose-500/40",
    P1: "bg-amber-500/20 text-amber-400 border-amber-500/40",
    P2: "bg-yellow-500/20 text-yellow-400 border-yellow-500/40",
    P3: "bg-blue-500/20 text-blue-400 border-blue-500/40",
    P4: "bg-slate-500/20 text-slate-400 border-slate-500/40",
  };

  return (
    <div className="space-y-6 max-w-7xl mx-auto p-4 sm:p-6 lg:p-8">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <Link href="/admin/guardian">
            <Button variant="secondary" size="sm" className="h-9 w-9 p-0 rounded-xl">
              <ArrowLeft className="h-4 w-4" />
            </Button>
          </Link>
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Incident Registry</h1>
            <p className="text-xs text-muted-foreground">
              Complete history of operational anomalies and recovery events
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Button variant="secondary" size="sm" onClick={fetchIncidents} className="flex items-center gap-1.5">
            <RotateCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </Button>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center gap-3 p-3 rounded-xl border border-border bg-card/60 backdrop-blur-sm text-xs">
        <div className="flex items-center gap-1.5 text-muted-foreground font-semibold">
          <Filter className="h-3.5 w-3.5" />
          <span>Filters:</span>
        </div>

        <select
          value={severityFilter}
          onChange={(e) => setSeverityFilter(e.target.value)}
          className="p-1.5 rounded-lg border border-border bg-background focus:outline-none"
        >
          <option value="">All Severities</option>
          <option value="P0">P0 - Critical</option>
          <option value="P1">P1 - High</option>
          <option value="P2">P2 - Moderate</option>
          <option value="P3">P3 - Minor</option>
          <option value="P4">P4 - Info</option>
        </select>

        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="p-1.5 rounded-lg border border-border bg-background focus:outline-none"
        >
          <option value="">All Statuses</option>
          <option value="DETECTED">DETECTED</option>
          <option value="TRIAGING">TRIAGING</option>
          <option value="RECOVERING">RECOVERING</option>
          <option value="VERIFYING">VERIFYING</option>
          <option value="RESOLVED">RESOLVED</option>
          <option value="ESCALATED">ESCALATED</option>
          <option value="CLOSED">CLOSED</option>
          <option value="FALSE_POSITIVE">FALSE_POSITIVE</option>
        </select>

        <span className="ml-auto text-muted-foreground font-mono text-[11px]">
          {incidents.length} incidents found
        </span>
      </div>

      {/* Incidents Table */}
      <div className="rounded-xl border border-border bg-card/60 overflow-hidden shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-muted/50 border-b border-border text-muted-foreground uppercase text-[10px]">
              <tr>
                <th className="py-3 px-4"># Number</th>
                <th className="py-3 px-4">Severity</th>
                <th className="py-3 px-4">Title</th>
                <th className="py-3 px-4">Subsystems</th>
                <th className="py-3 px-4">Status</th>
                <th className="py-3 px-4">Detected At</th>
                <th className="py-3 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {incidents.length > 0 ? (
                incidents.map((inc) => (
                  <tr key={inc.id} className="hover:bg-muted/40 transition-colors">
                    <td className="py-3 px-4 font-mono font-bold text-foreground">
                      #{inc.incident_number}
                    </td>
                    <td className="py-3 px-4">
                      <span
                        className={cn(
                          "px-2 py-0.5 rounded text-[10px] font-bold border",
                          severityBadge[inc.severity] || severityBadge.P3
                        )}
                      >
                        {inc.severity}
                      </span>
                    </td>
                    <td className="py-3 px-4 font-medium max-w-[320px] truncate">
                      {inc.title}
                    </td>
                    <td className="py-3 px-4 text-muted-foreground">
                      {inc.affected_subsystems?.join(", ") || "—"}
                    </td>
                    <td className="py-3 px-4 font-mono font-semibold">
                      {inc.status}
                    </td>
                    <td className="py-3 px-4 text-muted-foreground font-mono text-[11px]">
                      {new Date(inc.detected_at).toLocaleString()}
                    </td>
                    <td className="py-3 px-4 text-right">
                      <Link href={`/admin/guardian/incidents/${inc.id}`}>
                        <Button size="sm" variant="ghost" className="h-7 text-xs flex items-center gap-1">
                          <span>Details</span>
                          <ChevronRight className="h-3 w-3" />
                        </Button>
                      </Link>
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={7} className="py-12 text-center text-muted-foreground">
                    {loading ? "Loading incident registry..." : "No incidents match the selected filters."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

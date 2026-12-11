"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowLeft,
  ShieldAlert,
  RotateCw,
  CheckCircle,
  XCircle,
  AlertTriangle,
  Clock,
  Terminal,
} from "lucide-react";

import { guardianApi } from "@/services/guardianApi";
import { RecoveryPlanSummary } from "@/types/guardian";
import { RecoveryApprovalModal } from "@/components/guardian/RecoveryApprovalModal";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

export default function GuardianRecoveryPage() {
  const [plans, setPlans] = useState<RecoveryPlanSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedPlan, setSelectedPlan] = useState<RecoveryPlanSummary | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [statusFilter, setStatusFilter] = useState<string>("");

  const fetchPlans = async () => {
    setLoading(true);
    try {
      const data = await guardianApi.getRecoveryPlans({
        status: statusFilter || undefined,
        limit: 100,
      });
      setPlans(data);
    } catch (err) {
      console.error("Failed to load recovery plans:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchPlans();
  }, [statusFilter]);

  const handleApprove = async (id: string, notes?: string) => {
    await guardianApi.approveRecoveryPlan(id, notes);
    await fetchPlans();
  };

  const handleReject = async (id: string, reason: string) => {
    await guardianApi.rejectRecoveryPlan(id, reason);
    await fetchPlans();
  };

  const statusBadge = {
    PROPOSED: "bg-blue-500/10 text-blue-400 border-blue-500/20",
    PENDING_APPROVAL: "bg-amber-500/20 text-amber-400 border-amber-500/40 animate-pulse font-bold",
    APPROVED: "bg-emerald-500/10 text-emerald-400 border-emerald-500/20",
    REJECTED: "bg-rose-500/10 text-rose-400 border-rose-500/20",
    EXECUTING: "bg-purple-500/10 text-purple-400 border-purple-500/20",
    COMPLETED: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40 font-semibold",
    FAILED: "bg-rose-500/20 text-rose-300 border-rose-500/40 font-semibold",
    ROLLED_BACK: "bg-slate-500/10 text-slate-400 border-slate-500/20",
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
            <h1 className="text-2xl font-bold tracking-tight">Recovery Governance Queue</h1>
            <p className="text-xs text-muted-foreground">
              Review and authorize bounded recovery actions proposed by Guardian engines
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Button variant="secondary" size="sm" onClick={fetchPlans} className="flex items-center gap-1.5">
            <RotateCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            <span>Refresh</span>
          </Button>
        </div>
      </div>

      {/* Filter Bar */}
      <div className="flex items-center gap-3 p-3 rounded-xl border border-border bg-card/60 backdrop-blur-sm text-xs">
        <span className="text-muted-foreground font-semibold">Filter:</span>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="p-1.5 rounded-lg border border-border bg-background focus:outline-none"
        >
          <option value="">All Recovery Plans</option>
          <option value="PENDING_APPROVAL">Pending Approval Only</option>
          <option value="APPROVED">Approved</option>
          <option value="COMPLETED">Completed</option>
          <option value="FAILED">Failed</option>
          <option value="REJECTED">Rejected</option>
        </select>
        <span className="ml-auto text-muted-foreground font-mono text-[11px]">
          {plans.length} plans loaded
        </span>
      </div>

      {/* Table */}
      <div className="rounded-xl border border-border bg-card/60 overflow-hidden shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-muted/50 border-b border-border text-muted-foreground uppercase text-[10px]">
              <tr>
                <th className="py-3 px-4">Action Type</th>
                <th className="py-3 px-4">Engine</th>
                <th className="py-3 px-4">Risk Level</th>
                <th className="py-3 px-4">Approval Gate</th>
                <th className="py-3 px-4">Status</th>
                <th className="py-3 px-4">Created At</th>
                <th className="py-3 px-4 text-right">Governance</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {plans.length > 0 ? (
                plans.map((p) => (
                  <tr key={p.id} className="hover:bg-muted/40 transition-colors">
                    <td className="py-3 px-4 font-mono font-bold text-foreground">
                      {p.action_type}
                    </td>
                    <td className="py-3 px-4 text-muted-foreground capitalize">
                      {p.proposed_by_engine}
                    </td>
                    <td className="py-3 px-4 font-semibold">
                      <span
                        className={cn(
                          p.risk_level === "HIGH" || p.risk_level === "CRITICAL"
                            ? "text-rose-400"
                            : p.risk_level === "MEDIUM"
                            ? "text-amber-400"
                            : "text-emerald-400"
                        )}
                      >
                        {p.risk_level}
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      {p.requires_approval ? (
                        <span className="px-2 py-0.5 rounded bg-amber-500/10 text-amber-400 border border-amber-500/30 text-[10px] font-bold">
                          Required
                        </span>
                      ) : (
                        <span className="text-muted-foreground text-[10px]">Auto-Permitted</span>
                      )}
                    </td>
                    <td className="py-3 px-4">
                      <span
                        className={cn(
                          "px-2 py-0.5 rounded text-[10px] border",
                          statusBadge[p.status] || statusBadge.PROPOSED
                        )}
                      >
                        {p.status}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-muted-foreground font-mono text-[11px]">
                      {new Date(p.created_at).toLocaleString()}
                    </td>
                    <td className="py-3 px-4 text-right">
                      {p.status === "PENDING_APPROVAL" ? (
                        <Button
                          size="sm"
                          variant="primary"
                          className="h-7 text-xs bg-amber-500 hover:bg-amber-600 text-black font-semibold"
                          onClick={() => {
                            setSelectedPlan(p);
                            setModalOpen(true);
                          }}
                        >
                          Decide
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          variant="ghost"
                          className="h-7 text-xs text-muted-foreground"
                          onClick={() => {
                            setSelectedPlan(p);
                            setModalOpen(true);
                          }}
                        >
                          View
                        </Button>
                      )}
                    </td>
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={7} className="py-12 text-center text-muted-foreground">
                    {loading ? "Loading recovery queue..." : "No recovery plans match the query."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Approval / Rejection Modal */}
      <RecoveryApprovalModal
        plan={selectedPlan}
        isOpen={modalOpen}
        onClose={() => setModalOpen(false)}
        onApprove={handleApprove}
        onReject={handleReject}
      />
    </div>
  );
}

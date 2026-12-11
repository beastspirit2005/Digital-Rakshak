"use client";

import React, { useState } from "react";
import { AlertTriangle, CheckCircle, XCircle, ShieldAlert, Loader2 } from "lucide-react";
import { RecoveryPlanSummary } from "@/types/guardian";
import { Button } from "@/components/ui/button";

interface RecoveryApprovalModalProps {
  plan: RecoveryPlanSummary | null;
  isOpen: boolean;
  onClose: () => void;
  onApprove: (id: string, notes?: string) => Promise<void>;
  onReject: (id: string, reason: string) => Promise<void>;
}

export function RecoveryApprovalModal({
  plan,
  isOpen,
  onClose,
  onApprove,
  onReject,
}: RecoveryApprovalModalProps) {
  const [notes, setNotes] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [mode, setMode] = useState<"APPROVE" | "REJECT">("APPROVE");

  if (!isOpen || !plan) return null;

  const handleAction = async () => {
    setSubmitting(true);
    try {
      if (mode === "APPROVE") {
        await onApprove(plan.id, notes);
      } else {
        if (!rejectReason.trim()) {
          alert("A valid rejection reason is required.");
          setSubmitting(false);
          return;
        }
        await onReject(plan.id, rejectReason);
      }
      onClose();
    } catch (err: any) {
      alert(`Action failed: ${err.message || err}`);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-background/80 backdrop-blur-sm p-4 animate-in fade-in">
      <div className="w-full max-w-lg rounded-xl border border-border bg-card p-6 shadow-2xl space-y-5">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-lg bg-amber-500/10 text-amber-500 border border-amber-500/30">
            <ShieldAlert className="h-6 w-6" />
          </div>
          <div>
            <h3 className="font-bold text-lg">Human Governance: Recovery Plan</h3>
            <p className="text-xs text-muted-foreground">Action requires explicit administrator authorization</p>
          </div>
        </div>

        {/* Plan Summary Card */}
        <div className="p-4 rounded-lg bg-muted/50 border border-border space-y-2 text-xs">
          <div className="flex justify-between">
            <span className="text-muted-foreground">Engine:</span>
            <span className="font-semibold">{plan.proposed_by_engine}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">Action Type:</span>
            <span className="font-mono font-bold text-primary">{plan.action_type}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">Risk Level:</span>
            <span className="font-bold text-amber-400">{plan.risk_level}</span>
          </div>
          {plan.action_description && (
            <div className="pt-2 border-t border-border/40 text-muted-foreground">
              {plan.action_description}
            </div>
          )}
        </div>

        {/* Decision Mode Toggle */}
        <div className="grid grid-cols-2 gap-2">
          <Button
            variant={mode === "APPROVE" ? "primary" : "secondary"}
            size="sm"
            onClick={() => setMode("APPROVE")}
            className="flex items-center gap-2"
          >
            <CheckCircle className="h-4 w-4" />
            <span>Approve Execution</span>
          </Button>
          <Button
            variant={mode === "REJECT" ? "danger" : "secondary"}
            size="sm"
            onClick={() => setMode("REJECT")}
            className="flex items-center gap-2"
          >
            <XCircle className="h-4 w-4" />
            <span>Reject Plan</span>
          </Button>
        </div>

        {/* Inputs */}
        {mode === "APPROVE" ? (
          <div>
            <label className="text-xs font-semibold block mb-1.5">Approval Notes (Optional)</label>
            <textarea
              className="w-full text-xs p-3 rounded-lg border border-border bg-background focus:outline-none focus:ring-1 focus:ring-primary"
              rows={3}
              placeholder="Authorization details or operational context..."
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </div>
        ) : (
          <div>
            <label className="text-xs font-semibold block mb-1.5 text-rose-400">
              Rejection Reason (Required)
            </label>
            <textarea
              className="w-full text-xs p-3 rounded-lg border border-rose-500/30 bg-background focus:outline-none focus:ring-1 focus:ring-rose-500"
              rows={3}
              placeholder="State reason for denying execution..."
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
            />
          </div>
        )}

        <div className="flex justify-end gap-2 pt-2">
          <Button variant="secondary" size="sm" onClick={onClose} disabled={submitting}>
            Cancel
          </Button>
          <Button
            variant={mode === "APPROVE" ? "primary" : "danger"}
            size="sm"
            onClick={handleAction}
            disabled={submitting}
            className="flex items-center gap-1.5"
          >
            {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
            <span>Confirm {mode === "APPROVE" ? "Approval" : "Rejection"}</span>
          </Button>
        </div>
      </div>
    </div>
  );
}

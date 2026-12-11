"use client";

import { api } from "@/lib/api";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useAuthStore } from "@/lib/auth-store";
import { CheckCircle, ShieldAlert, CreditCard, Building2, Activity } from "lucide-react";
import { Card, CardHeader } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { StatBlock } from "@/components/ui/stat";
import { DataTable, type Column } from "@/components/ui/data-table";
import { TableSkeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/ui/empty-state";
import { Rise } from "@/components/ui/motion";
import { useToast } from "@/components/ui/toast";

interface TakedownPolicy {
  id: number;
  case_number: string;
  target: string;
  target_type: string;
  action: string;
  reason: string;
  created_at: string;
}



export default function BankerDashboard() {
  const { token } = useAuthStore();
  const toast = useToast();
  const [policies, setPolicies] =useState<TakedownPolicy[]>([]);
  const [loading, setLoading] = useState(true);
  const [processing, setProcessing] = useState<number | null>(null);

useEffect(() => {
  const fetchPendingPolicies = async () => {
    if (!token) return;

    try {
      setLoading(true);

      const res = await fetch(
        api("/takedowns/pending"),
        {
          headers: {
            Authorization: `Bearer ${token}`,
          },
        }
      );

      if (!res.ok) {
        throw new Error(
          "Failed to load pending statutory directives."
        );
      }

      const data = await res.json();

      setPolicies(Array.isArray(data) ? data : []);
    } catch (error) {
      console.error(
        "Failed to load pending directives:",
        error
      );

      setPolicies([]);

      toast(
        "danger",
        "Pending statutory directives couldn't be loaded."
      );
    } finally {
      setLoading(false);
    }
  };

  fetchPendingPolicies();
}, [token]);
const approvePolicy = async (id: number) => {
  if (!token) return;

  setProcessing(id);

  try {
    const res = await fetch(
      api(`/takedowns/${id}/approve`),
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`,
        },
      }
    );

    if (!res.ok) {
      throw new Error(
        "The statutory directive couldn't be enforced."
      );
    }

    setPolicies((prev) =>
      prev.filter((policy) => policy.id !== id)
    );

    toast("success", "Statutory account lien enforced successfully.");
  } catch (error) {
    console.warn(
      "Error enforcing statutory lien:",
      error
    );

    toast(
      "danger",
      "The statutory directive couldn't be enforced."
    );
  } finally {
    setProcessing(null);
  }
};  
const columns: Column<TakedownPolicy>[] = [
    {
      key: "target",
      header: "Target Account / VPA",
      mobile: "title",
      render: (p) => <span className="font-semibold text-ink break-all tabular font-mono">{p.target}</span>,
    },
    {
      key: "case_number",
      header: "Docket Reference",
      render: (p) => <span className="tabular text-ink-2 font-mono">{p.case_number}</span>,
    },
    {
      key: "target_type",
      header: "Entity Type",
      render: (p) => <Badge className="uppercase">{p.target_type}</Badge>,
    },
    {
      key: "action",
      header: "Statutory Action",
      render: (p) => <span className="capitalize text-ink">{p.action.replace(/_/g, " ")}</span>,
    },
    {
      key: "reason",
      header: "Evidentiary Ground",
      mobile: "meta",
      render: (p) => (
        <span className="text-ink-2 block max-w-xs truncate" title={p.reason}>
          {p.reason}
        </span>
      ),
    },
    {
      key: "approve",
      header: "",
      align: "right",
      mobile: "trailing",
      render: (p) => (
        <Button
          variant="danger"
          size="sm"
          loading={processing === p.id}
          onClick={() => approvePolicy(p.id)}
        >
          Enforce Statutory Lien
        </Button>
      ),
    },
  ];

  return (
    <div className="space-y-6 pt-2">
      <Rise>
        <PageHeader
          title="Bank Nodal Operations & Statutory Lien Desk"
          sub="Section 91 BNSS preservation directives, mule account liens, and disputed transaction debit freezes awaiting nodal sign-off."
          actions={
            <div className="flex items-center gap-2">
              <Link href="/banker/transactions">
                <Button variant="secondary" size="md" className="inline-flex items-center gap-1.5 border border-line">
                  <CreditCard className="w-4 h-4 text-accent" />
                  Live Transaction Stream
                </Button>
              </Link>
              <Link href="/business">
                <Button variant="primary" size="md" className="inline-flex items-center gap-1.5">
                  <Building2 className="w-4 h-4" />
                  Core Banking API
                </Button>
              </Link>
            </div>
          }
        />
      </Rise>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Rise index={1}>
          <StatBlock label="Pending Lien Directives" value={policies.length} />
        </Rise>
        <Rise index={2}>
          <StatBlock label="Transaction Stream" value="Online & Active" />
        </Rise>
        <Rise index={3}>
          <StatBlock label="1930 Coordination" value="Connected" />
        </Rise>
      </div>

      <Rise index={1}>
        <Card>
          <CardHeader
            title="Pending Statutory Liens & Directives"
            sub={loading ? undefined : `${policies.length} awaiting nodal enforcement`}
            action={
              !loading && policies.length > 0 ? (
                <Badge tone="warning">
                  <ShieldAlert className="w-3 h-3" />
                  Action needed
                </Badge>
              ) : undefined
            }
          />
          {loading ? (
            <TableSkeleton rows={4} />
          ) : policies.length === 0 ? (
            <EmptyState
              icon={CheckCircle}
              title="All clear"
              body="No pending account lien or preservation directives awaiting your review."
            />
          ) : (
            <DataTable columns={columns} rows={policies} rowKey={(p) => p.id} />
          )}
        </Card>
      </Rise>
    </div>
  );
}
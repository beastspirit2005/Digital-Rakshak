"use client";

import React, { useEffect, useState } from "react";
import axios from "axios";
import { Building2, PhoneCall, Search, ShieldCheck } from "lucide-react";

import { api } from "@/lib/api";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/field";

interface VerifiedDirectoryProps {
  token: string | null;
}

export function VerifiedDirectoryCard({ token }: VerifiedDirectoryProps) {
  const [query, setQuery] = useState("");
  const [domains, setDomains] = useState<Array<{ domain: string; category: string }>>([]);
  const [helplines, setHelplines] = useState<Array<{ number: string; label: string }>>([]);

  useEffect(() => {
    let active = true;
    async function loadDir() {
      if (!token) return;
      try {
        const res = await axios.get(api(`/scan/verified-directory?q=${encodeURIComponent(query)}`), {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!active) return;
        setDomains(res.data?.domains || []);
        setHelplines(res.data?.helplines || []);
      } catch {
        // Optional helper
      }
    }
    const timer = setTimeout(loadDir, 180);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [query, token]);

  if (!token) return null;

  return (
    <Card className="p-6 border-border/60 space-y-4">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div>
          <h3 className="font-bold text-base flex items-center gap-2 text-foreground">
            <ShieldCheck className="w-4 h-4 text-emerald-500" /> Verified Official Bank, Gov &amp; Helpline Directory
          </h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Cross-check genuine banking portals, government websites, and toll-free helplines before trusting any caller or SMS.
          </p>
        </div>
        <div className="relative w-full sm:w-64">
          <Search className="w-3.5 h-3.5 text-muted-foreground absolute left-3 top-2.5" />
          <Input
            placeholder="Search sbi, rbi, 1930..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="h-9 pl-8 text-xs"
          />
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
        <div className="space-y-2">
          <div className="font-semibold text-muted-foreground uppercase tracking-wider flex items-center gap-1.5">
            <Building2 className="w-3.5 h-3.5" /> Official Portals ({domains.length})
          </div>
          <div className="max-h-48 overflow-y-auto space-y-1.5 pr-1">
            {domains.slice(0, 20).map((d) => (
              <div key={d.domain} className="p-2 rounded-lg bg-muted/30 border border-border/50 flex items-center justify-between gap-2">
                <span className="font-mono font-semibold text-foreground">{d.domain}</span>
                <span className="text-[10px] text-emerald-500 font-medium">{d.category}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="space-y-2">
          <div className="font-semibold text-muted-foreground uppercase tracking-wider flex items-center gap-1.5">
            <PhoneCall className="w-3.5 h-3.5" /> Verified Helplines ({helplines.length})
          </div>
          <div className="max-h-48 overflow-y-auto space-y-1.5 pr-1">
            {helplines.map((h) => (
              <div key={h.number} className="p-2 rounded-lg bg-muted/30 border border-border/50 flex items-center justify-between gap-2">
                <span className="font-mono font-bold text-amber-500">{h.number}</span>
                <span className="text-muted-foreground truncate">{h.label}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </Card>
  );
}

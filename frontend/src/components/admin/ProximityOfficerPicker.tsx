"use client";

import React, { useEffect, useState } from "react";
import axios from "axios";
import { Loader2, MapPin, ShieldCheck, Sparkles, UserCheck } from "lucide-react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

export interface OfficerRecommendation {
  id: string;
  name: string;
  email: string;
  role: string;
  station: string;
  badge_number: string;
  designation?: string;
  phone?: string | null;
  city?: string | null;
  state?: string | null;
  active_cases: number;
  distance_km?: number | null;
  match_tier?: string;
  recommendation_reason?: string;
  recommended?: boolean;
}

interface ProximityOfficerPickerProps {
  caseRef: string;
  token: string | null;
  value: string;
  onChange: (officerId: string) => void;
  fallbackRoster?: Array<{
    id: string;
    name: string;
    email: string;
    role: string;
    station: string;
    badge_number: string;
    active_cases?: number;
  }>;
  tone?: "semantic" | "dark";
}

export function ProximityOfficerPicker({
  caseRef,
  token,
  value,
  onChange,
  fallbackRoster = [],
  tone = "semantic",
}: ProximityOfficerPickerProps) {
  const [loading, setLoading] = useState(true);
  const [recommendations, setRecommendations] = useState<OfficerRecommendation[]>([]);
  const [anchorLabel, setAnchorLabel] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    async function loadRecommendations() {
      if (!caseRef || !token) {
        setLoading(false);
        return;
      }
      setLoading(true);
      setLoadError(null);
      try {
        const res = await axios.get(
          api(`/cases/${encodeURIComponent(caseRef)}/recommended-officers`),
          {
            headers: { Authorization: `Bearer ${token}` },
            withCredentials: true,
          }
        );
        if (!active) return;
        const recs: OfficerRecommendation[] = res.data?.recommendations || [];
        setRecommendations(recs);

        const loc = res.data?.case_location;
        if (loc?.city || loc?.state) {
          setAnchorLabel([loc.city, loc.state].filter(Boolean).join(", "));
        } else if (loc?.latitude != null && loc?.longitude != null) {
          setAnchorLabel(`${Number(loc.latitude).toFixed(2)}, ${Number(loc.longitude).toFixed(2)}`);
        } else {
          setAnchorLabel(null);
        }
      } catch (err: any) {
        if (!active) return;
        setLoadError("Live proximity service unavailable; showing active roster.");
        setRecommendations([]);
      } finally {
        if (active) setLoading(false);
      }
    }
    loadRecommendations();
    return () => {
      active = false;
    };
  }, [caseRef, token]);

  const candidates: OfficerRecommendation[] =
    recommendations.length > 0
      ? recommendations
      : fallbackRoster.map((off) => ({
          ...off,
          active_cases: off.active_cases ?? 0,
          recommended: false,
        }));

  const topRecommended = candidates.filter((c) => c.recommended);
  const isDark = tone === "dark";

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <span
          className={cn(
            "inline-flex items-center gap-1.5 text-xs font-bold",
            isDark ? "text-gray-200" : "text-ink"
          )}
        >
          <Sparkles className="w-3.5 h-3.5 text-amber-400" />
          Proximity &amp; Caseload Recommendations
        </span>
        {anchorLabel && (
          <span
            className={cn(
              "inline-flex items-center gap-1 text-[11px]",
              isDark ? "text-gray-400" : "text-ink-3"
            )}
          >
            <MapPin className="w-3 h-3 text-accent" />
            {anchorLabel}
          </span>
        )}
      </div>

      {loading ? (
        <div
          className={cn(
            "flex items-center gap-2 p-3 rounded-xl border text-xs",
            isDark
              ? "bg-[#161c2e] border-white/10 text-gray-300"
              : "bg-surface-2 border-line text-ink-3"
          )}
        >
          <Loader2 className="w-3.5 h-3.5 animate-spin text-accent" />
          Ranking nearest verified cyber officers by distance and open caseload...
        </div>
      ) : (
        <>
          {loadError && (
            <p className={cn("text-[11px]", isDark ? "text-amber-300" : "text-amber-600 dark:text-amber-400")}>
              {loadError}
            </p>
          )}

          {topRecommended.length > 0 && (
            <div className="space-y-2 max-h-52 overflow-y-auto pr-1">
              {topRecommended.map((off, idx) => {
                const selected = value === off.id;
                return (
                  <button
                    key={off.id}
                    type="button"
                    onClick={() => onChange(off.id)}
                    className={cn(
                      "w-full text-left p-2.5 rounded-xl border transition-all space-y-1",
                      selected
                        ? isDark
                          ? "bg-amber-500/15 border-amber-400 ring-1 ring-amber-400/50"
                          : "bg-accent/10 border-accent ring-1 ring-accent/40"
                        : isDark
                          ? "bg-[#161c2e] border-white/10 hover:border-white/25"
                          : "bg-surface-2 border-line hover:border-accent/40"
                    )}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 min-w-0">
                        {selected ? (
                          <UserCheck className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                        ) : (
                          <ShieldCheck className="w-3.5 h-3.5 text-accent shrink-0" />
                        )}
                        <span
                          className={cn(
                            "text-xs font-bold truncate",
                            isDark ? "text-white" : "text-ink"
                          )}
                        >
                          {off.name}
                        </span>
                        <span
                          className={cn(
                            "text-[10px] font-semibold px-1.5 py-0.5 rounded uppercase shrink-0",
                            idx === 0
                              ? "bg-emerald-500/20 text-emerald-400"
                              : isDark
                                ? "bg-white/10 text-gray-300"
                                : "bg-surface-3 text-ink-2"
                          )}
                        >
                          {idx === 0 ? "Best Match" : "Recommended"}
                        </span>
                      </div>
                      {off.distance_km != null && (
                        <span className="text-[11px] font-mono font-bold text-emerald-400 shrink-0">
                          {off.distance_km.toFixed(1)} km
                        </span>
                      )}
                    </div>
                    <div
                      className={cn(
                        "flex items-center justify-between gap-2 text-[11px]",
                        isDark ? "text-gray-400" : "text-ink-3"
                      )}
                    >
                      <span className="truncate">
                        {off.station}
                        {off.badge_number && off.badge_number !== "N/A" ? ` · #${off.badge_number}` : ""}
                      </span>
                      <span className="shrink-0">
                        {off.active_cases} active
                      </span>
                    </div>
                    {off.recommendation_reason && (
                      <p
                        className={cn(
                          "text-[10px] leading-snug",
                          isDark ? "text-amber-300/90" : "text-accent-text"
                        )}
                      >
                        {off.recommendation_reason}
                      </p>
                    )}
                  </button>
                );
              })}
            </div>
          )}

          <div className="space-y-1">
            <label
              className={cn(
                "text-xs font-bold block",
                isDark ? "text-gray-300" : "text-ink"
              )}
            >
              All Verified Officers ({candidates.length})
            </label>
            <select
              className={cn(
                "w-full text-xs p-2.5 rounded-xl border font-medium focus:outline-none",
                isDark
                  ? "bg-[#161c2e] border-white/10 text-white focus:border-amber-500"
                  : "bg-surface-2 border-line text-ink focus:border-accent"
              )}
              value={value}
              onChange={(e) => onChange(e.target.value)}
            >
              <option value="">-- Choose an Authorized Officer --</option>
              {candidates.map((off) => {
                const distLabel = off.distance_km != null ? `[${off.distance_km.toFixed(1)} km] ` : "";
                const badgeLabel = off.badge_number && off.badge_number !== "N/A" ? `#${off.badge_number}` : off.email;
                return (
                  <option key={off.id} value={off.id}>
                    {distLabel}
                    {off.name} ({badgeLabel}) — {off.station} ({off.active_cases} active)
                  </option>
                );
              })}
            </select>
          </div>
        </>
      )}
    </div>
  );
}

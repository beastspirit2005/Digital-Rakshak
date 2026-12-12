"use client";

import { api } from "@/lib/api";
import { useEffect, useState, useMemo } from "react";
import { 
  FileText, 
  TrendingUp, 
  ShieldAlert, 
  CheckCircle2, 
  AlertCircle,
  Activity,
  Cpu,
  RefreshCw,
  Zap,
  Globe,
  Siren,
  Terminal,
  AlertTriangle,
  ChevronRight,
  BellRing
} from "lucide-react";
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
} from "recharts";
import axios from "axios";
import { useAuthStore } from "@/lib/auth-store";
import Link from "next/link";
import { motion } from "framer-motion";

const chartColors = [
  "#10b981", // emerald-500
  "#3b82f6", // blue-500
  "#f43f5e", // rose-500
  "#8b5cf6", // violet-500
  "#f59e0b", // amber-500
  "#06b6d4"  // cyan-500
];

interface CaseRow {
  id: string;
  case_number: string;
  scam_type_code?: string;
  city?: string;
  state?: string;
  priority: string;
  status: string;
  is_nudged?: boolean;
  last_nudged_at?: string;
}

export default function WorkbenchDashboard() {
  const [recentCases, setRecentCases] = useState<CaseRow[]>([]);
  const [statsData, setStatsData] = useState<any>({ total_cases: 0, resolved_cases: 0, high_priority: 0, under_review: 0 });
  const [trendData, setTrendData] = useState<any[]>([]);
  const [categoryData, setCategoryData] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0); // bumped by Retry to re-run the fetch effect
  const [telemetry, setTelemetry] = useState<string>("Loading telemetry...");
  const { token } = useAuthStore();

  // Upper bound for the dashboard requests, so an unresponsive backend ends in the error state instead of an endless spinner.
  const REQUEST_TIMEOUT_MS = 15000;

  useEffect(() => {
    const fetchData = async () => {
      try {
        const [casesRes, analyticsRes, telemetryRes] = await Promise.all([
          axios.get(api("/cases/?limit=10"), {
            headers: { Authorization: `Bearer ${token}` },
            timeout: REQUEST_TIMEOUT_MS,
          }),
          axios.get(api("/analytics/dashboard"), {
            headers: { Authorization: `Bearer ${token}` },
            timeout: REQUEST_TIMEOUT_MS,
          }),
          axios.get(api("/health/ai-telemetry")).catch(() => ({ data: { models: [] } }))
        ]);

        const qwenModel = telemetryRes.data?.models?.find((m: any) => m.id === "qwen-2.5-vl");
        if (qwenModel && qwenModel.vram_usage) {
          setTelemetry(qwenModel.vram_usage);
        } else {
          setTelemetry("Cloud Engine");
        }

        setRecentCases(casesRes.data.cases);

        const analytics = analyticsRes.data;
        setStatsData({
          ...analytics.stats,
          under_review: analytics.stats.total_cases - analytics.stats.resolved_cases
        });

        setTrendData(analytics.timeline || []);

        const types = analytics.scam_types || [];
        const totalCases = analytics.stats.total_cases || 1;
        setCategoryData(types.map((t: any, idx: number) => ({
          name: (t.name || "Unknown").replace(/_/g, " "),
          value: Math.round((t.value / totalCases) * 100),
          count: t.value,
          color: chartColors[idx % chartColors.length]
        })));
        setLoadError(null);
      } catch (err) {
        console.error("Failed to fetch dashboard data", err);
        if (axios.isAxiosError(err)) {
          if (err.code === "ECONNABORTED" || err.code === "ETIMEDOUT") {
            setLoadError(`The backend did not respond within ${REQUEST_TIMEOUT_MS / 1000} seconds.`);
          } else if (!err.response) {
            setLoadError("The backend could not be reached (network error).");
          } else {
            setLoadError(`The backend returned an error (HTTP ${err.response.status}).`);
          }
        } else {
          setLoadError("The dashboard response could not be processed.");
        }
      } finally {
        setLoading(false);
      }
    };
    if (token) fetchData();
  }, [token, attempt]);

  const handleRetry = () => {
    setLoading(true);
    setLoadError(null);
    setAttempt((n) => n + 1);
  };

  const nudgedCases = useMemo(() => recentCases.filter((c: any) => c.is_nudged), [recentCases]);

  // Telemetry value is shown only once the real reading has arrived (initial placeholder is hidden).
  const telemetryLoaded = telemetry !== "Loading telemetry...";

  const pageHeader = (
    <>
    {/* Top Title Bar & Status Banner */}
    <div className="flex flex-col gap-4 pb-4 border-b border-slate-200 dark:border-slate-800">
      <div className="flex items-center gap-3 min-w-0">
        <div className="shrink-0 p-3 rounded-xl bg-gradient-to-br from-emerald-950 to-emerald-600 text-white shadow-xl flex items-center justify-center border border-emerald-500/30">
          <Activity className="w-7 h-7 text-emerald-100" />
        </div>
        <div className="min-w-0">
          {/* Informational badge on its own line, above the heading */}
          <span className="inline-flex mb-1.5 px-2 py-0.5 rounded text-[10px] font-mono font-bold uppercase bg-emerald-500/10 dark:bg-emerald-500/20 text-emerald-700 dark:text-emerald-400 border border-emerald-500/20 dark:border-emerald-500/40 items-center gap-1">
            <Globe className="w-3 h-3" /> NATIONAL HUB
          </span>
          <h1 className="text-xl md:text-3xl font-black font-mono tracking-tight text-slate-900 dark:text-white uppercase">
            Investigator Workbench
          </h1>
          <p className="text-xs font-mono text-slate-500 dark:text-slate-400 mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-0.5">
            <span>Cyber Threat Activity</span>
            <span className="text-slate-300 dark:text-slate-600">•</span>
            <span className="text-emerald-600 dark:text-emerald-400 font-semibold flex items-center gap-1">
              <Cpu className="w-3 h-3" /> Hardware telemetry{telemetryLoaded ? `: ${telemetry}` : ""}
            </span>
          </p>
        </div>
      </div>

      {/* Quick links: own row below the title block, aligned right */}
      <div className="flex flex-wrap items-center justify-end gap-3">
        <Link
          href="/workbench/map"
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-mono font-bold bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-emerald-600 dark:text-emerald-400 shadow-md dark:shadow-lg transition-all border border-emerald-200 dark:border-emerald-500/30"
        >
          <Globe className="w-4 h-4" /> Spatial Intelligence Map
        </Link>
        <Link
          href="/workbench/counterfeit"
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-mono font-bold bg-rose-50 dark:bg-rose-950 hover:bg-rose-100 dark:hover:bg-rose-900 text-rose-700 dark:text-rose-400 shadow-md dark:shadow-lg transition-all border border-rose-200 dark:border-rose-500/30"
        >
          <Siren className="w-4 h-4" /> Counterfeit Hub
        </Link>
      </div>
    </div>
    </>
  );

  // No access token: nothing can be requested, so show why instead of waiting forever.
  if (!token) {
    return (
      <div className="min-h-screen bg-slate-50 dark:bg-slate-950 text-slate-800 dark:text-slate-100 p-4 md:p-6 space-y-6 font-sans">
        {pageHeader}
        <div role="status" className="p-4 rounded-xl border border-amber-500/40 bg-amber-500/10 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5 text-amber-600 dark:text-amber-400" />
            <div>
              <h2 className="text-sm font-mono font-bold uppercase tracking-wider text-amber-700 dark:text-amber-300">Sign in required</h2>
              <p className="text-xs font-mono text-slate-600 dark:text-slate-300 mt-1">
                Workbench data needs an authenticated session. No access token is present, so no dashboard data was requested.
              </p>
            </div>
          </div>
          <Link
            href="/auth/login"
            className="self-start sm:self-auto shrink-0 inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-mono font-bold bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-amber-700 dark:text-amber-300 border border-amber-500/40 transition-all"
          >
            Sign in <ChevronRight className="w-3.5 h-3.5" />
          </Link>
        </div>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 dark:bg-slate-950 text-slate-600 dark:text-slate-300">
        <div className="flex flex-col items-center gap-3">
          <RefreshCw className="w-8 h-8 animate-spin text-emerald-500 dark:text-emerald-400" />
          <p className="font-mono text-sm tracking-wide">Loading Workbench Dashboard...</p>
        </div>
      </div>
    );
  }

  // Request failed or timed out: show the real failure with a retry, not zeroed dashboard figures.
  if (loadError) {
    return (
      <div className="min-h-screen bg-slate-50 dark:bg-slate-950 text-slate-800 dark:text-slate-100 p-4 md:p-6 space-y-6 font-sans">
        {pageHeader}
        <div role="alert" className="p-4 rounded-xl border border-rose-500/50 bg-rose-500/10 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <AlertCircle className="w-5 h-5 shrink-0 mt-0.5 text-rose-600 dark:text-rose-400" />
            <div>
              <h2 className="text-sm font-mono font-bold uppercase tracking-wider text-rose-700 dark:text-rose-300">Workbench data unavailable</h2>
              <p className="text-xs font-mono text-slate-600 dark:text-slate-300 mt-1">{loadError}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleRetry}
            className="self-start sm:self-auto shrink-0 inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-mono font-bold bg-white dark:bg-slate-900 hover:bg-slate-50 dark:hover:bg-slate-800 text-rose-700 dark:text-rose-400 border border-rose-200 dark:border-rose-500/30 transition-all"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950 text-slate-800 dark:text-slate-100 p-4 md:p-6 space-y-6 font-sans">
      {pageHeader}

      {/* Urgent Admin Inquiry Alert Banner */}
      {nudgedCases.length > 0 && (
        <div className="p-4 rounded-xl border border-rose-500/50 bg-gradient-to-r from-rose-500/20 via-rose-500/10 to-amber-500/10 shadow-lg flex flex-col md:flex-row md:items-center justify-between gap-4 animate-in fade-in duration-300">
          <div className="flex items-start md:items-center gap-3">
            <div className="p-2.5 rounded-lg bg-rose-600 text-white shadow-md animate-pulse shrink-0">
              <AlertTriangle className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-sm font-bold text-rose-600 dark:text-rose-400 font-mono tracking-wide flex items-center gap-1.5">
                  ACTION REQUIRED: {nudgedCases.length} CASE INQUIRY{nudgedCases.length > 1 ? "IES" : ""} DISPATCHED
                </h3>
                <span className="text-[10px] font-black px-2 py-0.5 rounded-full bg-rose-500/20 text-rose-500 border border-rose-500/40">
                  ADMIN SLA SUPERVISION
                </span>
              </div>
              <p className="text-xs text-slate-600 dark:text-slate-300 mt-1">
                Platform Administrator requested expedited investigation remarks or evidentiary updates on priority assigned case(s).
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <Link
              href={`/workbench/reports?case=${nudgedCases[0].case_number}&action=nudge`}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-bold bg-rose-600 hover:bg-rose-500 text-white shadow-md transition-all tracking-wide"
            >
              <BellRing className="w-4 h-4 animate-bounce" />
              <span>Review Inquiry ({nudgedCases[0].case_number})</span>
              <ChevronRight className="w-4 h-4" />
            </Link>
          </div>
        </div>
      )}

      {/* Top KPI Metrics Matrix */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 font-mono">
        <div className="p-4 rounded-xl bg-white dark:bg-slate-900/80 border border-slate-200 dark:border-slate-800 flex items-center justify-between relative overflow-hidden group shadow-sm">
          <div className="absolute inset-0 bg-gradient-to-r from-emerald-500/5 to-transparent opacity-0 group-hover:opacity-100 transition-opacity" />
          <div className="relative z-10">
            <span className="text-[10px] text-slate-500 dark:text-slate-400 uppercase block tracking-wider flex items-center gap-1">
              <Terminal className="w-3 h-3 text-slate-400 dark:text-slate-500" /> Total Cases Ingested
            </span>
            <span className="text-2xl font-black text-slate-900 dark:text-white mt-1 block tabular-nums">{statsData.total_cases}</span>
            <span className="text-[10px] text-emerald-600 dark:text-emerald-400 flex items-center gap-1 mt-1">
              Real-time synchronization active
            </span>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-rose-50/50 dark:bg-rose-950/20 border border-rose-200 dark:border-rose-900/50 flex items-center justify-between relative overflow-hidden group shadow-sm">
          <div className="absolute inset-0 bg-gradient-to-r from-rose-500/10 to-transparent opacity-0 group-hover:opacity-100 transition-opacity" />
          <div className="relative z-10">
            <span className="text-[10px] text-rose-700 dark:text-rose-400/70 uppercase block tracking-wider flex items-center gap-1">
              <AlertCircle className="w-3 h-3 text-rose-600 dark:text-rose-500" /> High Priority Threats
            </span>
            <span className="text-2xl font-black text-rose-900 dark:text-rose-100 mt-1 block tabular-nums">{statsData.high_priority}</span>
            <span className="text-[10px] text-rose-600 dark:text-rose-400 flex items-center gap-1 mt-1">
              Requires immediate action
            </span>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-amber-50/50 dark:bg-amber-950/20 border border-amber-200 dark:border-amber-900/50 flex items-center justify-between relative overflow-hidden group shadow-sm">
          <div className="absolute inset-0 bg-gradient-to-r from-amber-500/10 to-transparent opacity-0 group-hover:opacity-100 transition-opacity" />
          <div className="relative z-10">
            <span className="text-[10px] text-amber-700 dark:text-amber-400/70 uppercase block tracking-wider flex items-center gap-1">
              <ShieldAlert className="w-3 h-3 text-amber-600 dark:text-amber-500" /> Pending Investigation
            </span>
            <span className="text-2xl font-black text-amber-900 dark:text-amber-100 mt-1 block tabular-nums">{statsData.under_review}</span>
            <span className="text-[10px] text-amber-600 dark:text-amber-400 flex items-center gap-1 mt-1">
              Queued for review
            </span>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-emerald-50/50 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-900/50 flex items-center justify-between relative overflow-hidden group shadow-sm">
          <div className="absolute inset-0 bg-gradient-to-r from-emerald-500/10 to-transparent opacity-0 group-hover:opacity-100 transition-opacity" />
          <div className="relative z-10">
            <span className="text-[10px] text-emerald-700 dark:text-emerald-400/70 uppercase block tracking-wider flex items-center gap-1">
              <CheckCircle2 className="w-3 h-3 text-emerald-600 dark:text-emerald-500" /> Successfully Resolved
            </span>
            <span className="text-2xl font-black text-emerald-950 dark:text-emerald-100 mt-1 block tabular-nums">{statsData.resolved_cases}</span>
            <span className="text-[10px] text-emerald-600 dark:text-emerald-400 flex items-center gap-1 mt-1">
              Cases closed
            </span>
          </div>
        </div>
      </div>

      {/* Charts Section */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 p-4 md:p-6 rounded-xl bg-white dark:bg-slate-900/80 border border-slate-200 dark:border-slate-800 font-mono flex flex-col shadow-sm">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-sm font-bold text-slate-800 dark:text-slate-200 uppercase tracking-widest flex items-center gap-2">
                <TrendingUp className="w-4 h-4 text-emerald-600 dark:text-emerald-400" /> Tactical Threat Trend
              </h2>
              <p className="text-xs text-slate-400 dark:text-slate-500 mt-1">Daily incident report volume across all vectors</p>
            </div>
          </div>
          
          <div className="flex-1 min-h-[250px] mt-4">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={trendData} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                <defs>
                  <linearGradient id="fillReports" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#10b981" stopOpacity={0.3} />
                    <stop offset="95%" stopColor="#10b981" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <XAxis 
                  dataKey="date" 
                  stroke="#64748b" 
                  tick={{ fill: '#64748b', fontSize: 10, fontFamily: 'monospace' }}
                  tickLine={false}
                  axisLine={false}
                  dy={10}
                />
                <YAxis 
                  stroke="#64748b" 
                  tick={{ fill: '#64748b', fontSize: 10, fontFamily: 'monospace' }}
                  tickLine={false}
                  axisLine={false}
                />
                <Tooltip 
                  contentStyle={{ backgroundColor: '#020617', border: '1px solid #334155', borderRadius: '8px', fontFamily: 'monospace', fontSize: '12px', color: '#f1f5f9' }}
                  itemStyle={{ color: '#10b981' }}
                />
                <Area 
                  type="monotone" 
                  dataKey="reports" 
                  name="Daily Incidents"
                  stroke="#10b981" 
                  strokeWidth={2} 
                  fill="url(#fillReports)" 
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="p-4 md:p-6 rounded-xl bg-white dark:bg-slate-900/80 border border-slate-200 dark:border-slate-800 font-mono flex flex-col shadow-sm">
          <div className="flex items-center justify-between mb-2">
            <div>
              <h2 className="text-sm font-bold text-slate-800 dark:text-slate-200 uppercase tracking-widest flex items-center gap-2">
                <PieChart className="w-4 h-4 text-emerald-600 dark:text-emerald-400" /> Attack Vectors
              </h2>
              <p className="text-xs text-slate-400 dark:text-slate-500 mt-1">Classification breakdown</p>
            </div>
          </div>
          
          <div className="flex-1 relative min-h-[200px] flex items-center justify-center my-4">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie
                  data={categoryData}
                  cx="50%"
                  cy="50%"
                  innerRadius="65%"
                  outerRadius="85%"
                  paddingAngle={3}
                  dataKey="value"
                  stroke="currentColor"
                  className="text-white dark:text-slate-900"
                  strokeWidth={3}
                >
                  {categoryData.map((entry, index) => (
                    <Cell key={`cell-${index}`} fill={entry.color} />
                  ))}
                </Pie>
                <Tooltip 
                  contentStyle={{ backgroundColor: '#020617', border: '1px solid #334155', borderRadius: '8px', fontFamily: 'monospace', fontSize: '12px', color: '#f1f5f9' }}
                />
              </PieChart>
            </ResponsiveContainer>
            <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
              <span className="font-black text-2xl text-slate-900 dark:text-white tabular-nums">{statsData.total_cases}</span>
              <span className="text-[10px] text-slate-400 dark:text-slate-500 uppercase tracking-wider mt-0.5">Total</span>
            </div>
          </div>
          
          <div className="grid grid-cols-1 gap-y-2 mt-2">
            {categoryData.slice(0, 4).map((cat) => (
              <div key={cat.name} className="flex items-center justify-between text-xs">
                <span className="flex items-center gap-2 text-slate-500 dark:text-slate-400 truncate pr-2">
                  <span className="w-2.5 h-2.5 rounded-sm shrink-0" style={{ backgroundColor: cat.color }} />
                  {cat.name}
                </span>
                <span className="text-slate-800 dark:text-slate-200 font-bold tabular-nums shrink-0">{cat.value}%</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Recent Threat Reports Table */}
      <div className="p-4 md:p-6 rounded-xl bg-white dark:bg-slate-900/80 border border-slate-200 dark:border-slate-800 font-mono shadow-sm">
        <div className="flex items-center justify-between mb-6 border-b border-slate-200 dark:border-slate-800 pb-4">
          <div>
            <h2 className="text-sm font-bold text-slate-800 dark:text-slate-200 uppercase tracking-widest flex items-center gap-2">
              <FileText className="w-4 h-4 text-emerald-600 dark:text-emerald-400" /> Active Intelligence Vault
            </h2>
            <p className="text-xs text-slate-400 dark:text-slate-500 mt-1">Recent unredacted cyber case files</p>
          </div>
          <Link href="/workbench/reports" className="text-xs font-bold text-emerald-600 dark:text-emerald-400 hover:text-emerald-500 dark:hover:text-emerald-300 underline underline-offset-4 decoration-emerald-500/40">
            View All Records
          </Link>
        </div>
        
        <div className="overflow-x-auto">
          {recentCases.length === 0 ? (
            <div className="py-12 flex flex-col items-center justify-center text-slate-400 dark:text-slate-500">
              <FileText className="w-8 h-8 mb-3 opacity-20" />
              <p className="text-sm">No recent cases loaded into the vault.</p>
            </div>
          ) : (
            <table className="w-full text-left text-xs text-slate-700 dark:text-slate-300">
              <thead className="bg-slate-100 dark:bg-slate-950/50 text-slate-500 uppercase tracking-wider">
                <tr>
                  <th className="px-4 py-3 font-semibold rounded-l-lg border-b border-slate-200 dark:border-slate-800">Case ID</th>
                  <th className="px-4 py-3 font-semibold border-b border-slate-200 dark:border-slate-800">Attack Vector</th>
                  <th className="px-4 py-3 font-semibold border-b border-slate-200 dark:border-slate-800">Jurisdiction</th>
                  <th className="px-4 py-3 font-semibold border-b border-slate-200 dark:border-slate-800">Threat Priority</th>
                  <th className="px-4 py-3 font-semibold rounded-r-lg border-b border-slate-200 dark:border-slate-800 text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800/50">
                {recentCases.map((c) => (
                  <tr
                    key={c.id}
                    className={`transition-colors group ${
                      c.is_nudged
                        ? "bg-rose-500/10 hover:bg-rose-500/15 border-l-2 border-rose-500"
                        : "hover:bg-slate-100/50 dark:hover:bg-slate-800/30"
                    }`}
                  >
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-2 flex-wrap">
                        <Link 
                          href={c.is_nudged ? `/workbench/reports?case=${c.case_number}&action=nudge` : `/workbench/workspace/${c.case_number}`} 
                          className={`font-bold flex items-center gap-2 ${
                            c.is_nudged
                              ? "text-rose-600 dark:text-rose-400 hover:text-rose-500"
                              : "text-emerald-600 dark:text-emerald-400 group-hover:text-emerald-700 dark:group-hover:text-emerald-300"
                          }`}
                        >
                          <Zap className="w-3 h-3 opacity-50" /> {c.case_number}
                        </Link>
                        {c.is_nudged && (
                          <span className="inline-flex items-center gap-1 text-[9px] font-black px-1.5 py-0.5 rounded-full bg-rose-600 text-white animate-pulse">
                            <BellRing className="w-2.5 h-2.5" /> Action Req
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-slate-500 dark:text-slate-400 capitalize">
                      {(c.scam_type_code || "Unknown").replace(/_/g, " ")}
                    </td>
                    <td className="px-4 py-3.5 text-slate-500 dark:text-slate-400">
                      {c.city ? `${c.city}${c.state ? `, ${c.state}` : ""}` : "Unknown"}
                    </td>
                    <td className="px-4 py-3.5">
                      <span className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider inline-flex items-center gap-1 ${
                        c.priority.toLowerCase() === 'high' ? 'bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20' :
                        c.priority.toLowerCase() === 'medium' ? 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20' :
                        'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20'
                      }`}>
                        {c.priority}
                      </span>
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <span className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider inline-block ${
                        ['resolved', 'closed'].includes(c.status.toLowerCase()) ? 'text-slate-600 dark:text-slate-400 bg-slate-100 dark:bg-slate-800' :
                        'text-sky-600 dark:text-sky-400 bg-sky-50 dark:bg-sky-500/10 border border-sky-200 dark:border-sky-500/20'
                      }`}>
                        {c.status.replace(/_/g, " ")}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
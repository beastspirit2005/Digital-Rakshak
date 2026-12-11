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
  const [telemetry, setTelemetry] = useState<string>("Loading telemetry...");
  const { token } = useAuthStore();

  

  useEffect(() => {
    const fetchData = async () => {
      try {
        const [casesRes, analyticsRes, telemetryRes] = await Promise.all([
        axios.get(api("/cases/?limit=10"), {
  headers: {
    Authorization: `Bearer ${token}`
  }
}),
         axios.get(api("/analytics/dashboard"), {
  headers: {
    Authorization: `Bearer ${token}`
  }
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
        
      } catch (err) {
        console.error("Failed to fetch dashboard data", err);
      } finally {
        setLoading(false);
      }
    };
if (token) fetchData();
  }, [token]);

  const nudgedCases = useMemo(() => recentCases.filter((c: any) => c.is_nudged), [recentCases]);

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

  return (
    <div className="min-h-screen bg-bg text-ink p-4 md:p-6 space-y-6 font-sans">
      {/* Top Title Bar & Status Banner */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-4 border-b border-line">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-control bg-accent/10 border border-accent/25 text-accent flex items-center justify-center shrink-0">
            <Activity className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl md:text-2xl font-bold tracking-tight text-ink">
                Investigator Workbench
              </h1>
              <span className="px-2 py-0.5 rounded text-[10px] font-mono font-semibold uppercase bg-surface-2 text-ink-2 border border-line flex items-center gap-1">
                <Globe className="w-3 h-3 text-accent" /> National Hub
              </span>
            </div>
            <p className="text-xs text-ink-2 mt-0.5 flex items-center gap-2">
              <span>Threat Activity Feed</span>
              <span className="text-ink-3">•</span>
              <span className="font-mono text-ink-2 flex items-center gap-1">
                <Cpu className="w-3 h-3 text-accent" /> Hardware: {telemetry}
              </span>
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <Link
            href="/workbench/orchestrator"
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-control text-xs font-medium bg-accent text-accent-ink hover:bg-accent-hover shadow-xs transition-colors"
          >
            <Cpu className="w-4 h-4" /> DR-IO Orchestrator
          </Link>
          <Link
            href="/workbench/map"
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-control text-xs font-medium bg-surface hover:bg-surface-2 text-ink shadow-xs border border-line transition-colors"
          >
            <Globe className="w-4 h-4 text-accent" /> Spatial Map
          </Link>
          <Link
            href="/workbench/counterfeit"
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-control text-xs font-medium bg-surface hover:bg-surface-2 text-ink shadow-xs border border-line transition-colors"
          >
            <Siren className="w-4 h-4 text-rose-500" /> Counterfeit Hub
          </Link>
        </div>
      </div>

      {/* Urgent Admin Inquiry Alert Banner */}
      {nudgedCases.length > 0 && (
        <div className="p-4 rounded-card border border-rose-500/30 bg-red-500/5 shadow-xs flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div className="flex items-start md:items-center gap-3">
            <div className="p-2 rounded-control bg-red-500/10 text-red-600 dark:text-red-400 border border-red-500/20 shrink-0">
              <AlertTriangle className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-xs font-bold text-red-600 dark:text-red-400 font-mono tracking-wide">
                  ACTION REQUIRED: {nudgedCases.length} CASE INQUIRY{nudgedCases.length > 1 ? "IES" : ""} PENDING
                </h3>
                <span className="text-[10px] font-semibold px-2 py-0.5 rounded bg-red-500/10 text-red-600 dark:text-red-400 border border-red-500/20">
                  Admin SLA Supervision
                </span>
              </div>
              <p className="text-xs text-ink-2 mt-1">
                Platform Administrator requested expedited investigation remarks or evidentiary updates on priority assigned case(s).
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <Link
              href={`/workbench/reports?case=${nudgedCases[0].case_number}&action=nudge`}
              className="inline-flex items-center gap-2 px-3.5 py-2 rounded-control text-xs font-semibold bg-danger text-white hover:bg-danger/90 shadow-xs transition-colors"
            >
              <BellRing className="w-4 h-4" />
              <span>Review Inquiry ({nudgedCases[0].case_number})</span>
              <ChevronRight className="w-4 h-4" />
            </Link>
          </div>
        </div>
      )}

      {/* Top KPI Metrics Matrix */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <div className="p-4 rounded-card bg-surface border border-line shadow-xs">
          <span className="text-xs text-ink-2 uppercase block tracking-wider font-mono">
            Total Ingested
          </span>
          <span className="text-2xl font-bold text-ink mt-1 block tabular-nums">{statsData.total_cases}</span>
          <span className="text-[11px] text-ink-3 mt-1 block">
            Real-time synchronization
          </span>
        </div>

        <div className="p-4 rounded-card bg-surface border border-line shadow-xs">
          <span className="text-xs text-red-600 dark:text-red-400 uppercase block tracking-wider font-mono">
            High Priority Threats
          </span>
          <span className="text-2xl font-bold text-red-600 dark:text-red-400 mt-1 block tabular-nums">{statsData.high_priority}</span>
          <span className="text-[11px] text-ink-3 mt-1 block">
            Requires active triage
          </span>
        </div>

        <div className="p-4 rounded-card bg-surface border border-line shadow-xs">
          <span className="text-xs text-amber-600 dark:text-amber-400 uppercase block tracking-wider font-mono">
            Pending Investigation
          </span>
          <span className="text-2xl font-bold text-amber-600 dark:text-amber-400 mt-1 block tabular-nums">{statsData.under_review}</span>
          <span className="text-[11px] text-ink-3 mt-1 block">
            Queued for nodal review
          </span>
        </div>

        <div className="p-4 rounded-card bg-surface border border-line shadow-xs">
          <span className="text-xs text-emerald-600 dark:text-emerald-400 uppercase block tracking-wider font-mono">
            Successfully Resolved
          </span>
          <span className="text-2xl font-bold text-emerald-600 dark:text-emerald-400 mt-1 block tabular-nums">{statsData.resolved_cases}</span>
          <span className="text-[11px] text-ink-3 mt-1 block">
            Evidence dockets closed
          </span>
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
      <div className="p-4 md:p-6 rounded-card bg-surface border border-line shadow-xs">
        <div className="flex items-center justify-between mb-4 border-b border-line pb-3">
          <div>
            <h2 className="text-sm font-bold text-ink uppercase tracking-wider flex items-center gap-2">
              <FileText className="w-4 h-4 text-accent" /> Active Case Files
            </h2>
            <p className="text-xs text-ink-2 mt-0.5">Recent evidentiary records under investigation</p>
          </div>
          <Link href="/workbench/reports" className="text-xs font-semibold text-accent hover:underline">
            View All Records
          </Link>
        </div>
        
        <div className="overflow-x-auto">
          {recentCases.length === 0 ? (
            <div className="py-12 flex flex-col items-center justify-center text-ink-3">
              <FileText className="w-8 h-8 mb-3 opacity-20" />
              <p className="text-sm">No recent cases loaded into the vault.</p>
            </div>
          ) : (
            <table className="w-full text-left text-xs text-ink">
              <thead className="bg-surface-2 text-ink-2 uppercase tracking-wider">
                <tr>
                  <th className="px-4 py-2.5 font-semibold border-b border-line">Case ID</th>
                  <th className="px-4 py-2.5 font-semibold border-b border-line">Attack Vector</th>
                  <th className="px-4 py-2.5 font-semibold border-b border-line">Jurisdiction</th>
                  <th className="px-4 py-2.5 font-semibold border-b border-line">Threat Priority</th>
                  <th className="px-4 py-2.5 font-semibold border-b border-line text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {recentCases.map((c) => (
                  <tr
                    key={c.id}
                    className={`transition-colors group ${
                      c.is_nudged
                        ? "bg-red-500/5 hover:bg-red-500/10 border-l-2 border-red-500"
                        : "hover:bg-surface-2/60"
                    }`}
                  >
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2 flex-wrap">
                        <Link 
                          href={c.is_nudged ? `/workbench/reports?case=${c.case_number}&action=nudge` : `/workbench/workspace/${c.case_number}`} 
                          className="font-mono font-semibold text-accent hover:underline flex items-center gap-1.5"
                        >
                          <Zap className="w-3 h-3 opacity-60" /> {c.case_number}
                        </Link>
                        {c.is_nudged && (
                          <span className="inline-flex items-center gap-1 text-[9px] font-bold px-1.5 py-0.5 rounded bg-red-500/10 text-red-600 dark:text-red-400 border border-red-500/20">
                            <BellRing className="w-2.5 h-2.5" /> Action Req
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-ink-2 capitalize">
                      {(c.scam_type_code || "Unknown").replace(/_/g, " ")}
                    </td>
                    <td className="px-4 py-3 text-ink-2">
                      {c.city ? `${c.city}${c.state ? `, ${c.state}` : ""}` : "Unknown"}
                    </td>
                    <td className="px-4 py-3">
                      <span className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider inline-flex items-center gap-1 ${
                        c.priority.toLowerCase() === 'high' || c.priority.toLowerCase() === 'critical' ? 'bg-red-500/10 text-red-600 dark:text-red-400 border border-red-500/20' :
                        c.priority.toLowerCase() === 'medium' ? 'bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20' :
                        'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20'
                      }`}>
                        {c.priority}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <span className="px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider inline-block bg-surface-2 text-ink-2 border border-line">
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
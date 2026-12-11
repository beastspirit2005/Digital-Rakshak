"use client";

import Link from "next/link";
import { 
  ArrowRight, 
  CheckCircle2, 
  Activity, 
  Shield, 
  Layers, 
  Database, 
  Building2, 
  FileCheck2, 
  Network,
  Lock,
  Server,
  Zap,
  Globe
} from "lucide-react";
import { motion, useReducedMotion, useScroll, useTransform } from "framer-motion";
import { Card } from "@/components/ui/card";
import { useAuthStore } from "@/lib/auth-store";
import { useState, useEffect, useRef } from "react";
import { SiteHeader } from "@/components/layout/site-header";
import { SiteFooter } from "@/components/layout/site-footer";
import { FAQSection } from "@/components/landing/FAQsection";
import { NationalAlertTicker } from "@/components/landing/NationalAlertTicker";

const STEPS = [
  {
    stepNumber: "01",
    title: "Secure Evidence Ingestion",
    body: "Citizens, institutions, or officers submit scam messages, call logs, QR codes, or bank transactions with cryptographic SHA-256 evidence sealing.",
  },
  {
    stepNumber: "02",
    title: "Ten Specialized Domain Engines",
    body: "Autonomous engines extract entities, fingerprint modus operandi, verify threat databases, and correlate syndicates across state jurisdictions.",
  },
  {
    stepNumber: "03",
    title: "Coordinated Institutional Action",
    body: "Law enforcement receives evidentiary investigation dockets, nodal bank officers execute statutory account liens, and citizens receive case updates.",
  },
];

const PLATFORM_CAPABILITIES = [
  {
    value: "10 Domain Engines",
    label: "Autonomous Guardian Core",
    description: "Self-healing Sentinel, Database, Memory, and Syndicate analysis",
  },
  {
    value: "SHA-256 Chain",
    label: "Cryptographic Evidence Sealing",
    description: "Statutory tamper-evident digital audit trail",
  },
  {
    value: "Multi-Agency",
    label: "Institutional Coordination",
    description: "Citizen, Police, Bank Nodal, and Admin portals",
  },
  {
    value: "Cytoscape Graphs",
    label: "Topological Syndicate Clustering",
    description: "Cross-jurisdiction entity correlation and hub discovery",
  },
];

export default function LandingPage() {
  const { isAuthenticated } = useAuthStore();
  const [mounted, setMounted] = useState(false);
  const reduced = useReducedMotion();

  const howItWorksRef = useRef<HTMLElement>(null);
  const { scrollYProgress: howItWorksProgress } = useScroll({
    target: howItWorksRef,
    offset: ["start end", "start 0.35"],
  });
  const howItWorksBg = useTransform(
    howItWorksProgress,
    [0, 1],
    ["#090d16", "#ffffff"]
  );

  useEffect(() => {
    setMounted(true);
  }, []);

  return (
    <div className="min-h-screen bg-[#F8FAFC] selection:bg-[#F59E0B] selection:text-[#08131A] overflow-x-hidden">
      <SiteHeader />

      <main>
        {/* Enterprise Deep Navy Hero */}
        <section 
          id="about" 
          className="bg-[#090d16] text-[#E7EEF3] relative overflow-hidden border-b border-white/10 pt-16 pb-20 sm:pt-24 sm:pb-28"
        >
          {/* Subtle grid mesh */}
          <div className="absolute inset-0 bg-[linear-gradient(rgba(255,255,255,0.03)_1px,transparent_1px),linear-gradient(90deg,rgba(255,255,255,0.03)_1px,transparent_1px)] bg-[size:32px_32px] pointer-events-none" />

          <div className="max-w-7xl mx-auto px-6 relative z-10 grid lg:grid-cols-12 gap-12 items-center">
            
            {/* LEFT (7 cols on Desktop) - Text Content & Authority */}
            <div className="lg:col-span-7 flex flex-col justify-center">
              <div className="inline-flex items-center gap-2 bg-white/5 border border-white/10 px-3 py-1 rounded-[4px] text-xs font-mono font-medium text-amber-400 mb-6 w-fit">
                <span className="w-2 h-2 rounded-full bg-emerald-400 inline-block" />
                NATIONAL CYBERCRIME INTELLIGENCE &amp; RESPONSE PLATFORM
              </div>
              
              <h1 className="font-sans font-bold text-3xl sm:text-5xl leading-tight tracking-tight text-white">
                One incident report can dismantle an entire <span className="text-amber-400">scam syndicate.</span>
              </h1>
              
              <p className="text-base sm:text-lg text-slate-300 mt-6 max-w-2xl leading-relaxed font-sans">
                Digital Rakshak aggregates cybercrime telemetry across India, seals digital evidence with cryptographic hash chains, correlates organized financial networks, and accelerates statutory enforcement across law enforcement and banking authorities.
              </p>
              
              <div className="flex flex-row gap-4 mt-8 flex-wrap">
                <Link
                  href="/report"
                  className="inline-flex items-center justify-center h-11 px-5 rounded-control bg-amber-500 text-slate-950 font-semibold text-sm hover:bg-amber-400 transition-colors shadow-xs group"
                >
                  <Shield className="w-4 h-4 mr-2" />
                  Report Cyber Incident
                  <ArrowRight className="w-4 h-4 ml-2 group-hover:translate-x-0.5 transition-transform" />
                </Link>
                <Link
                  href="/workbench"
                  className="inline-flex items-center justify-center h-11 px-5 rounded-control bg-slate-900 text-slate-200 border border-slate-700 font-medium text-sm hover:bg-slate-800 transition-colors"
                >
                  <Network className="w-4 h-4 mr-2 text-amber-400" />
                  Investigator Workbench
                </Link>
                <Link
                  href="/banker"
                  className="inline-flex items-center justify-center h-11 px-5 rounded-control bg-slate-900 text-slate-200 border border-slate-700 font-medium text-sm hover:bg-slate-800 transition-colors"
                >
                  <Building2 className="w-4 h-4 mr-2 text-blue-400" />
                  Bank Nodal Operations
                </Link>
              </div>

              {/* Trust & Compliance Markers */}
              <div className="grid grid-cols-3 gap-4 pt-8 mt-8 border-t border-white/10 text-xs text-slate-400 font-mono">
                <div>
                  <span className="block text-slate-200 font-semibold font-sans">Section 91 BNSS</span>
                  Preservation Directives
                </div>
                <div>
                  <span className="block text-slate-200 font-semibold font-sans">RBI &amp; NPCI</span>
                  Statutory Account Liens
                </div>
                <div>
                  <span className="block text-slate-200 font-semibold font-sans">1930 Helpline</span>
                  Inter-Agency Dispatch
                </div>
              </div>
            </div>

            {/* RIGHT (5 cols on Desktop) - Authentic Architecture & Coordination Card Matrix */}
            <div className="lg:col-span-5 w-full">
              <div className="bg-[#0f172a] border border-white/10 rounded-modal p-6 shadow-xl space-y-4">
                <div className="flex items-center justify-between border-b border-white/10 pb-3">
                  <div className="flex items-center gap-2">
                    <Server className="w-4 h-4 text-amber-400" />
                    <span className="font-mono text-xs font-semibold text-white uppercase tracking-wider">
                      Rakshak Operational Stack
                    </span>
                  </div>
                  <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 font-medium">
                    ACTIVE
                  </span>
                </div>

                <div className="space-y-3">
                  <div className="p-3 bg-slate-900/80 border border-white/5 rounded-control flex items-start gap-3">
                    <Shield className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                    <div>
                      <h4 className="text-xs font-semibold text-white">Citizen Incident Intake</h4>
                      <p className="text-[11px] text-slate-400 mt-0.5 leading-relaxed">
                        Multimodal ingestion for SMS, WhatsApp, voice phishing, and UPI transaction dispute records.
                      </p>
                    </div>
                  </div>

                  <div className="p-3 bg-slate-900/80 border border-white/5 rounded-control flex items-start gap-3">
                    <Network className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                    <div>
                      <h4 className="text-xs font-semibold text-white">Syndicate Graph Analysis</h4>
                      <p className="text-[11px] text-slate-400 mt-0.5 leading-relaxed">
                        Cytoscape topological clustering connecting mule accounts, SIM hubs, and spoofed domains.
                      </p>
                    </div>
                  </div>

                  <div className="p-3 bg-slate-900/80 border border-white/5 rounded-control flex items-start gap-3">
                    <Building2 className="w-4 h-4 text-blue-400 shrink-0 mt-0.5" />
                    <div>
                      <h4 className="text-xs font-semibold text-white">Bank Nodal Enforcement Desk</h4>
                      <p className="text-[11px] text-slate-400 mt-0.5 leading-relaxed">
                        Immediate statutory debit lien orders and preservation directives for identified mule entities.
                      </p>
                    </div>
                  </div>

                  <div className="p-3 bg-slate-900/80 border border-white/5 rounded-control flex items-start gap-3">
                    <FileCheck2 className="w-4 h-4 text-purple-400 shrink-0 mt-0.5" />
                    <div>
                      <h4 className="text-xs font-semibold text-white">Guardian Resilience &amp; Evidence Audit</h4>
                      <p className="text-[11px] text-slate-400 mt-0.5 leading-relaxed">
                        10 autonomous micro-engines with SHA-256 cryptographic chain verification.
                      </p>
                    </div>
                  </div>
                </div>

                <div className="pt-3 border-t border-white/10 flex items-center justify-between text-[11px] font-mono text-slate-400">
                  <span>Engine Consensus: 6-factor</span>
                  <span className="text-emerald-400">Integrity: Sealed</span>
                </div>
              </div>
            </div>

          </div>
        </section>

        <NationalAlertTicker />

        {/* Factual Enterprise Platform Capabilities */}
        <section
          id="features"
          className="bg-[#090d16] border-y border-white/10 py-12"
        >
          <div className="max-w-7xl mx-auto px-6">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
              {PLATFORM_CAPABILITIES.map((cap) => (
                <div
                  key={cap.label}
                  className="border-l-2 border-amber-500/40 pl-4 py-1"
                >
                  <p className="font-mono font-bold text-xl text-white">
                    {cap.value}
                  </p>
                  <p className="text-xs font-semibold text-amber-400 uppercase tracking-wider mt-1">
                    {cap.label}
                  </p>
                  <p className="text-xs text-slate-400 mt-1 leading-relaxed">
                    {cap.description}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* How it Works Section */}
        <section
          id="how-it-works"
          ref={howItWorksRef}
          className="py-16 sm:py-24 bg-white border-b border-slate-200"
        >
          <div className="max-w-6xl mx-auto px-6">
            <div className="text-center max-w-2xl mx-auto mb-12">
              <span className="text-xs font-mono font-bold uppercase tracking-wider text-amber-600 block mb-2">
                Operational Lifecycle
              </span>
              <h2 className="font-sans font-bold text-2xl sm:text-3xl tracking-tight text-slate-900">
                From a single citizen report to coordinated institutional action.
              </h2>
            </div>
            
            <div className="grid md:grid-cols-3 gap-6 lg:gap-8 mt-8">
              {STEPS.map((step) => (
                <div 
                  key={step.title} 
                  className="p-6 bg-slate-50 border border-slate-200 rounded-card space-y-3"
                >
                  <div className="font-mono font-bold text-xs tracking-wider text-amber-600 flex items-center justify-between">
                    <span>STAGE {step.stepNumber}</span>
                    <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  </div>
                  <h3 className="font-sans font-bold text-base text-slate-900 leading-snug">
                    {step.title}
                  </h3>
                  <p className="text-sm text-slate-600 leading-relaxed">
                    {step.body}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        <FAQSection />
      </main>

      <SiteFooter />
    </div>
  );
}

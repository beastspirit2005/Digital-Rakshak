"use client";


import React, { useEffect, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import { api } from "@/lib/api";
import { ShieldAlert, PhoneCall } from "lucide-react";

export function NationalAlertTicker() {
  const [mounted, setMounted] = useState(false);
  const [alertItems, setAlertItems] = useState<React.ReactNode[]>([
    <span key="1" className="flex items-center gap-1.5"><ShieldAlert className="w-3.5 h-3.5 text-[#F59E0B] inline mr-1" />NATIONAL CYBER HELPLINE <span className="text-[#F59E0B] font-bold">1930</span>
    </span>,
    <span key="2">REPORT CYBER FRAUD IMMEDIATELY</span>,
    <span key="3" className="flex items-center gap-1.5 text-[#F59E0B] font-semibold tracking-wide">
      <a href="https://cybercrime.gov.in" target="_blank" rel="noopener noreferrer">
         cybercrime.gov.in
      </a>
    </span>,
    <span key="4">NEVER SHARE OTP</span>,
    <span key="5">VERIFY UPI REQUESTS</span>,
    <span key="6">REPORT WITHIN THE GOLDEN HOUR</span>,
    <span key="7" className="flex items-center gap-1.5">
       CALL <span className="text-[#F59E0B] font-bold">1930</span> FOR IMMEDIATE ASSISTANCE
    </span>,
  ]);
  const reducedMotion = useReducedMotion();

  useEffect(() => {
    setMounted(true);
    const controller = new AbortController();

    const loadAlerts = async () => {
      try {
        const res = await fetch(api("/cases/alerts"), {
          signal: controller.signal,
          headers: { Accept: "application/json" },
        });
        if (!res.ok) return;
        const data = await res.json();
        if (Array.isArray(data) && data.length > 0) {
          const liveAlerts = data.map((alert: any, idx: number) => (
            <span key={`live-${idx}`} className="text-[#EF4444] font-bold">
              {alert.text}
            </span>
          ));
          setAlertItems((prev) => [...liveAlerts, ...prev]);
        }
      } catch (err: any) {
        if (err?.name !== "AbortError") {
          // Keep static statutory advisories active if endpoint is initializing
          console.debug("[NationalAlertTicker] Live alerts currently unreachable; displaying static advisories.");
        }
      }
    };

    loadAlerts();
    return () => controller.abort();
  }, []);

  if (!mounted) return null;

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5, ease: [0.16, 1, 0.3, 1] }}
      className="w-full bg-[#08131A] relative overflow-hidden border-t border-b border-[#253540]/50 select-none z-20"
    >
      {/* Subtle vector grid texture */}
      <div className="absolute inset-0 bg-[linear-gradient(rgba(37,53,64,0.08)_1px,transparent_1px),linear-gradient(90deg,rgba(37,53,64,0.08)_1px,transparent_1px)] bg-[size:32px_32px] pointer-events-none" />

      {/* Injecting marquee animation keyframes dynamically */}
      <style dangerouslySetInnerHTML={{ __html: `
        @keyframes marquee-infinite {
          0% { transform: translate3d(0, 0, 0); }
          100% { transform: translate3d(-50%, 0, 0); }
        }
        .animate-marquee-infinite {
          animation: marquee-infinite 45s linear infinite;
        }
      `}} />

      {/* MOBILE SCREEN LAYOUT */}
      <div className="md:hidden w-full flex items-center justify-center py-2.5 px-4 relative z-10">
        <div className="flex items-center gap-2 text-xs font-mono font-semibold text-slate-200">
          <span className="w-2 h-2 rounded-full bg-emerald-400 inline-block" />
          <span className="tracking-wide flex items-center gap-1.5">
            <PhoneCall className="w-3.5 h-3.5 text-amber-400" />
            National Cyber Helpline: <span className="text-amber-400 font-bold">1930</span>
          </span>
        </div>
      </div>

      {/* DESKTOP SCREEN LAYOUT */}
      <div className="hidden md:flex items-center w-full relative z-10">
        
        {/* Fixed Alert Badge status */}
        <div className="flex items-center gap-2 px-4 py-2.5 bg-[#0c151b] border-r border-white/10 shrink-0 z-20">
          <span className="w-2 h-2 rounded-full bg-emerald-400 inline-block" />
          <span className="text-[10px] uppercase tracking-wider font-bold text-slate-200 font-mono whitespace-nowrap">
            National Advisory Feed
          </span>
        </div>

        {/* Marquee Infinite Scrolling Track */}
        <div className="flex-1 overflow-hidden relative flex items-center py-3">
          <div 
            className={`flex whitespace-nowrap ${reducedMotion ? "" : "animate-marquee-infinite hover:[animation-play-state:paused]"}`}
            style={{ width: "max-content" }}
          >
            {/* Copy 1 */}
            <div className="flex items-center shrink-0">
              {alertItems.map((item, idx) => (
                <React.Fragment key={`set1-${idx}`}>
                  <span className="text-[11px] font-mono tracking-wider text-[#A7B4BD] font-medium uppercase flex items-center">
                    {item}
                  </span>
                  <span className="text-[#253540] mx-8 font-black select-none">•</span>
                </React.Fragment>
              ))}
            </div>

            {/* Copy 2 (Enables perfect seamless loop alignment) */}
            <div className="flex items-center shrink-0">
              {alertItems.map((item, idx) => (
                <React.Fragment key={`set2-${idx}`}>
                  <span className="text-[11px] font-mono tracking-wider text-[#A7B4BD] font-medium uppercase flex items-center">
                    {item}
                  </span>
                  <span className="text-[#253540] mx-8 font-black select-none">•</span>
                </React.Fragment>
              ))}
            </div>
          </div>
        </div>
      </div>
    </motion.div>
  );
}
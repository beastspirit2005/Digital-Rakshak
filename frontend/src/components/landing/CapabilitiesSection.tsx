"use client";

import { useRef } from "react";
import { motion, useReducedMotion, useScroll, useTransform } from "framer-motion";
import { Card } from "@/components/ui/card";

const CAPABILITIES = [
  {
    title: "10 Domain Engines",
    subtitle: "AUTONOMOUS GUARDIAN CORE",
    description: "Self-healing Sentinel, Database, Memory, and Syndicate analysis",
  },
  {
    title: "SHA-256 Chain",
    subtitle: "CRYPTOGRAPHIC EVIDENCE SEALING",
    description: "Statutory tamper-evident digital audit trail",
  },
  {
    title: "Multi-Agency",
    subtitle: "INSTITUTIONAL COORDINATION",
    description: "Citizen, Police, Bank Nodal, and Admin portals",
  },
  {
    title: "Cytoscape Graphs",
    subtitle: "TOPOLOGICAL SYNDICATE CLUSTERING",
    description: "Cross-jurisdiction entity correlation and hub discovery",
  },
];

/**
 * Four capability cards. Light styling mirrors the landing "How it works" section
 * (white background, #F8FAFC cards, #E2E8F0 borders, orange mono labels, charcoal headings).
 * 1 column on phones, 2 on tablets, 4 in one row from lg.
 */
export function CapabilitiesSection() {
  const reduced = useReducedMotion();

  // Dark→light entry: identical to the landing "How it works" scroll transition (same offsets and colours).
  const sectionRef = useRef<HTMLElement>(null);
  const { scrollYProgress } = useScroll({ target: sectionRef, offset: ["start end", "start 0.35"] });
  const bg = useTransform(scrollYProgress, [0, 1], ["#020617", "#ffffff"]);

  return (
    <motion.section
      ref={sectionRef}
      id="capabilities"
      style={reduced ? { backgroundColor: "#ffffff" } : { backgroundColor: bg }}
      className="py-20 sm:py-28"
    >
      <div className="max-w-6xl mx-auto px-6">
        <div className="text-center max-w-2xl mx-auto mb-16">
          <p className="font-serif italic text-lg text-[#64748B] mb-2">Capabilities</p>
          <h2 className="font-display font-bold text-2xl sm:text-3xl tracking-tight text-[#08131A]">
            Core platform capabilities
          </h2>
        </div>

        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-6">
          {CAPABILITIES.map((cap) => (
            <Card
              key={cap.title}
              className="h-full p-7 bg-[#F8FAFC] border border-[#E2E8F0] shadow-sm rounded-card relative hover:shadow-md hover:border-[#CBD5E1] transition-all duration-200"
            >
              <h3 className="font-display font-bold text-lg text-[#08131A] leading-snug">{cap.title}</h3>
              <p className="mt-2 font-mono font-extrabold text-[11px] tracking-widest text-[#F59E0B] leading-relaxed">
                {cap.subtitle}
              </p>
              <p className="text-sm text-[#475569] mt-3 leading-relaxed">{cap.description}</p>
            </Card>
          ))}
        </div>
      </div>
    </motion.section>
  );
}

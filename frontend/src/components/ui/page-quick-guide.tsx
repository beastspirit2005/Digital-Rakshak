"use client";

import { useEffect, useState } from "react";
import { usePathname } from "next/navigation";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { ChevronDown, ChevronUp, HelpCircle, BookOpen } from "lucide-react";

import { resolvePageGuide } from "@/lib/page-guides";
import { cn } from "@/lib/utils";

export function PageQuickGuide() {
  const pathname = usePathname();
  const reduced = useReducedMotion();
  const guide = resolvePageGuide(pathname);
  const [expanded, setExpanded] = useState(false);

  // Sync default or persisted state after mount cleanly inside async frame
  useEffect(() => {
    if (!guide) return;
    const storageKey = `dr_quick_guide:${pathname}`;
    const timer = setTimeout(() => {
      try {
        const saved = localStorage.getItem(storageKey);
        if (saved === "1") {
          setExpanded(true);
        } else if (saved === "0") {
          setExpanded(false);
        } else {
          setExpanded(Boolean(guide.defaultExpanded));
        }
      } catch {
        setExpanded(Boolean(guide.defaultExpanded));
      }
    }, 0);
    return () => clearTimeout(timer);
  }, [pathname, guide]);

  if (!guide) return null;

  const handleToggle = () => {
    const next = !expanded;
    setExpanded(next);
    try {
      localStorage.setItem(`dr_quick_guide:${pathname}`, next ? "1" : "0");
    } catch {
      // Ignore storage quota errors
    }
  };

  return (
    <section
      aria-label={`Quick guide for ${guide.title}`}
      className="rounded-xl border border-line bg-surface/90 shadow-xs backdrop-blur-xs overflow-hidden transition-colors"
    >
      <div className="px-4 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
        <div className="flex items-start sm:items-center gap-2.5 min-w-0">
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-pill bg-accent/12 text-accent-text border border-accent/25 text-[11px] font-bold uppercase tracking-wider shrink-0 mt-0.5 sm:mt-0">
            <HelpCircle className="w-3 h-3" />
            Quick Guide
          </span>
          <p className="text-xs sm:text-[13px] text-ink-2 leading-snug">
            <strong className="text-ink font-semibold mr-1.5">{guide.title}:</strong>
            {guide.summary}
          </p>
        </div>

        <button
          type="button"
          onClick={handleToggle}
          aria-expanded={expanded}
          className="inline-flex items-center gap-1.5 self-start sm:self-center shrink-0 px-2.5 py-1 rounded-control text-xs font-semibold text-ink-2 hover:text-ink hover:bg-surface-2 border border-line transition-colors cursor-pointer"
        >
          <BookOpen className="w-3.5 h-3.5 text-accent" />
          <span>{expanded ? "Hide steps" : `How to use (${guide.steps.length})`}</span>
          {expanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
        </button>
      </div>

      <AnimatePresence initial={false}>
        {expanded && (
          <motion.div
            initial={reduced ? { opacity: 1 } : { opacity: 0, height: 0 }}
            animate={reduced ? { opacity: 1 } : { opacity: 1, height: "auto" }}
            exit={reduced ? { opacity: 0 } : { opacity: 0, height: 0 }}
            transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
            className="overflow-hidden border-t border-line/70 bg-surface-2/55"
          >
            <div className="px-4 py-3.5 space-y-3">
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                {guide.steps.map((stepText, idx) => (
                  <div
                    key={idx}
                    className="p-2.5 rounded-control bg-surface border border-line/80 text-xs text-ink-2 flex items-start gap-2.5"
                  >
                    <span className="w-5 h-5 rounded-full bg-accent/15 text-accent-text font-mono font-bold text-[11px] flex items-center justify-center shrink-0 mt-0.5">
                      {idx + 1}
                    </span>
                    <span className="leading-relaxed">{stepText}</span>
                  </div>
                ))}
              </div>

              {guide.terms && guide.terms.length > 0 && (
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <span className="text-[11px] font-semibold text-ink-3 uppercase tracking-wider">
                    Plain Terms:
                  </span>
                  {guide.terms.map((item) => (
                    <div
                      key={item.term}
                      className={cn(
                        "inline-flex items-baseline gap-1.5 px-2.5 py-1 rounded-pill border border-line bg-surface text-[11px]"
                      )}
                    >
                      <span className="font-semibold text-ink">{item.term}:</span>
                      <span className="text-ink-3">{item.meaning}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}

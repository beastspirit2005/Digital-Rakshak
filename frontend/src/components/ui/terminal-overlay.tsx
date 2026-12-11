"use client";

import { motion, AnimatePresence } from "framer-motion";
import { Shield, Loader2, CheckCircle2 } from "lucide-react";

interface TerminalOverlayProps {
  open: boolean;
  logs: string[];
}

/**
 * Enterprise Report Intake Progress Modal.
 * Reassuring, clear, and dependable submission confirmation for citizens and investigators.
 */
export function TerminalOverlay({ open, logs }: TerminalOverlayProps) {
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-50 bg-black/60 backdrop-blur-xs flex items-center justify-center p-4"
        >
          <motion.div
            initial={{ scale: 0.95, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.95, opacity: 0 }}
            transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
            className="bg-surface max-w-md w-full rounded-modal overflow-hidden shadow-xl border border-line p-6 space-y-5"
          >
            {/* Header */}
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-control bg-accent/10 border border-accent/20 flex items-center justify-center text-accent shrink-0">
                <Shield className="w-5 h-5" />
              </div>
              <div className="min-w-0">
                <h3 className="font-sans font-semibold text-base text-ink tracking-tight">
                  Securing Incident Report
                </h3>
                <p className="text-xs text-ink-2 mt-0.5">
                  Verifying evidence integrity and registering complaint docket
                </p>
              </div>
            </div>

            {/* Stages / Log View */}
            <div className="bg-surface-2 border border-line rounded-control p-3.5 space-y-2.5">
              {logs.length === 0 ? (
                <div className="flex items-center gap-2.5 text-xs text-ink-2 py-1">
                  <Loader2 className="w-4 h-4 animate-spin text-accent" />
                  <span>Submitting encrypted report payload to server...</span>
                </div>
              ) : (
                logs.map((log, index) => {
                  const isDone = index < logs.length - 1;
                  const cleanText = log.replace(/^\[.*?\]\s*/, "");
                  return (
                    <div
                      key={index}
                      className="flex items-start gap-2.5 text-xs text-ink"
                    >
                      {isDone ? (
                        <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
                      ) : (
                        <Loader2 className="w-4 h-4 animate-spin text-accent shrink-0 mt-0.5" />
                      )}
                      <span className={isDone ? "text-ink-2" : "text-ink font-medium"}>
                        {cleanText}
                      </span>
                    </div>
                  );
                })
              )}
            </div>

            <p className="text-[11px] text-ink-3 text-center">
              Please do not refresh this window. Your complaint reference number is being generated.
            </p>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

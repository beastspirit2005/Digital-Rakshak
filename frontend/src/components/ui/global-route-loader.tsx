"use client";

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { usePathname, useSearchParams } from "next/navigation";
import { RakshakPageLoader } from "@/components/ui/rakshak-page-loader";

const PUBLIC_DARK_PREFIXES = [
  "/about",
  "/accessibility",
  "/business",
  "/contact",
  "/cookies",
  "/faq",
  "/locator",
  "/personal",
  "/prevention",
  "/privacy",
  "/security-disclaimer",
  "/terms",
];

function isPublicDarkPath(pathname: string): boolean {
  if (!pathname || pathname === "/") return true;
  return PUBLIC_DARK_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`)
  );
}

function getStatusForPath(pathname: string): { label: string; subtitle: string } {
  if (pathname.startsWith("/admin/guardian/swarms") || pathname.startsWith("/admin/swarms")) {
    return {
      label: "Synchronising Multi-Swarm Registry",
      subtitle: "GUARDIAN • SPECIALIST SWARMS",
    };
  }
  if (pathname.startsWith("/admin/deception")) {
    return {
      label: "Loading Defensive Deception Console",
      subtitle: "DR-DAE • ISOLATED TELEMETRY",
    };
  }
  if (pathname.startsWith("/admin/evolution")) {
    return {
      label: "Loading Agent Evolution Framework",
      subtitle: "RELEASE GOVERNANCE • SHADOW & CANARY",
    };
  }
  if (pathname.startsWith("/admin/guardian")) {
    return {
      label: "Synchronising Guardian Control Plane",
      subtitle: "SUPERVISORY TELEMETRY • L0 OBSERVE",
    };
  }
  if (pathname.startsWith("/admin")) {
    return {
      label: "Loading Command Governance Console",
      subtitle: "NATIONAL CYBER DEFENSE GRID",
    };
  }
  if (pathname.startsWith("/workbench/orchestrator")) {
    return {
      label: "Initializing DR-IO Investigative Orchestrator",
      subtitle: "DYNAMIC AGENT SELECTION • POLICY ENGINE",
    };
  }
  if (pathname.startsWith("/workbench") || pathname.startsWith("/police")) {
    return {
      label: "Initialising Investigation Workbench",
      subtitle: "MULTI-SWARM FORENSICS • RAIC",
    };
  }
  if (pathname.startsWith("/banker")) {
    return {
      label: "Opening Institutional Response Desk",
      subtitle: "FINANCIAL FRAUD ESCALATION",
    };
  }
  if (pathname.startsWith("/copilot") || pathname.startsWith("/voice")) {
    return {
      label: "Connecting Voice & Co-Pilot Intelligence",
      subtitle: "DR-VIS ROLE ASSISTANT",
    };
  }
  if (pathname.startsWith("/auth")) {
    return {
      label: "Securing Identity Portal",
      subtitle: "ZERO-TRUST AUTHENTICATION",
    };
  }
  return {
    label: "Loading Sovereign Shield Workspace",
    subtitle: "NATIONAL CYBER DEFENSE GRID",
  };
}

interface RouteObserverProps {
  onRouteSettled: (routeKey: string) => void;
}

function RouteChangeObserver({ onRouteSettled }: RouteObserverProps) {
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const searchStr = searchParams ? searchParams.toString() : "";
  const routeKey = `${pathname || ""}?${searchStr}`;

  useEffect(() => {
    onRouteSettled(routeKey);
  }, [routeKey, onRouteSettled]);

  return null;
}

export function GlobalRouteLoader() {
  const pathname = usePathname() || "/";
  const prefersReducedMotion = useReducedMotion();

  // Matches SSR initial render cleanly so hard page reloads display the shield immediately without hydration mismatch.
  const [isInitialBoot, setIsInitialBoot] = useState(true);
  const [isNavigating, setIsNavigating] = useState(false);

  const navStartAtRef = useRef<number>(0);
  const lastSettledKeyRef = useRef<string | null>(null);
  const dismissTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const failsafeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearNavTimers = useCallback(() => {
    if (dismissTimerRef.current) {
      clearTimeout(dismissTimerRef.current);
      dismissTimerRef.current = null;
    }
    if (failsafeTimerRef.current) {
      clearTimeout(failsafeTimerRef.current);
      failsafeTimerRef.current = null;
    }
  }, []);

  // Dismiss initial SSR/hydration boot screen after brief reveal
  useEffect(() => {
    const bootDelay = prefersReducedMotion ? 80 : 620;
    const timer = setTimeout(() => {
      setIsInitialBoot(false);
    }, bootDelay);
    return () => clearTimeout(timer);
  }, [prefersReducedMotion]);

  // Listen for same-origin client link clicks to initiate route transition overlay
  useEffect(() => {
    const startTransition = () => {
      clearNavTimers();
      navStartAtRef.current = Date.now();
      setIsNavigating(true);
      failsafeTimerRef.current = setTimeout(() => {
        setIsNavigating(false);
      }, 6000);
    };

    const handleDocumentClick = (e: MouseEvent) => {
      if (e.defaultPrevented || e.button !== 0) return;
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;

      const target = e.target as HTMLElement | null;
      const anchor = target?.closest("a");
      if (!anchor) return;
      if (anchor.target && anchor.target !== "_self") return;
      if (anchor.hasAttribute("download")) return;

      const rawHref = anchor.getAttribute("href");
      if (!rawHref || rawHref.startsWith("#") || rawHref.startsWith("mailto:") || rawHref.startsWith("tel:")) {
        return;
      }

      try {
        const dest = new URL(anchor.href, window.location.href);
        if (dest.origin !== window.location.origin) return;
        if (dest.pathname === window.location.pathname && dest.search === window.location.search) {
          return;
        }
        startTransition();
      } catch {
        // Ignore malformed URLs
      }
    };

    const handleCustomNavStart = () => startTransition();

    document.addEventListener("click", handleDocumentClick, true);
    window.addEventListener("dr:nav-start", handleCustomNavStart);
    return () => {
      document.removeEventListener("click", handleDocumentClick, true);
      window.removeEventListener("dr:nav-start", handleCustomNavStart);
      clearNavTimers();
    };
  }, [clearNavTimers]);

  const handleRouteSettled = useCallback(
    (routeKey: string) => {
      if (lastSettledKeyRef.current === null) {
        lastSettledKeyRef.current = routeKey;
        return;
      }
      if (lastSettledKeyRef.current === routeKey) {
        return;
      }
      lastSettledKeyRef.current = routeKey;

      const minDuration = prefersReducedMotion ? 40 : 340;
      const elapsed = Date.now() - navStartAtRef.current;
      const remaining = Math.max(0, minDuration - elapsed);

      if (dismissTimerRef.current) clearTimeout(dismissTimerRef.current);
      dismissTimerRef.current = setTimeout(() => {
        clearNavTimers();
        setIsNavigating(false);
      }, remaining);
    },
    [clearNavTimers, prefersReducedMotion]
  );

  const visible = isInitialBoot || isNavigating;
  const variant = isPublicDarkPath(pathname) ? "dark" : "auto";
  const statusCopy = getStatusForPath(pathname);

  return (
    <>
      <Suspense fallback={null}>
        <RouteChangeObserver onRouteSettled={handleRouteSettled} />
      </Suspense>

      {/* Top Sovereign Progress Beam */}
      <AnimatePresence>
        {visible && (
          <motion.div
            key="dr-top-progress-beam"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15 }}
            aria-hidden="true"
            className="fixed top-0 inset-x-0 z-[120] h-[3px] overflow-hidden bg-transparent pointer-events-none"
          >
            <div className="dr-progress-sweep h-full w-1/2 bg-gradient-to-r from-[#FF7A00] via-[#F59E0B] to-[#00D27F] shadow-[0_0_12px_rgba(245,158,11,0.65)]" />
          </motion.div>
        )}
      </AnimatePresence>

      {/* Fullscreen Custom Branded Screen Overlay */}
      <AnimatePresence>
        {visible && (
          <motion.div
            key="dr-fullscreen-route-loader"
            initial={{ opacity: 1 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: prefersReducedMotion ? 0.05 : 0.28, ease: [0.16, 1, 0.3, 1] }}
            className="fixed inset-0 z-[110] pointer-events-auto"
          >
            <RakshakPageLoader
              variant={variant}
              mode="fullscreen"
              statusLabel={statusCopy.label}
              subtitle={statusCopy.subtitle}
            />
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}

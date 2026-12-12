"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ChevronDown, Eye, LogOut, X } from "lucide-react";
import { cn } from "@/lib/utils";

export interface NavItem {
  name: string;
  short: string;
  href: string;
  icon: React.ComponentType<{ className?: string; strokeWidth?: number }>;
}

export interface NavSection {
  label: string;
  items: NavItem[];
}

export type PersonaType = "admin" | "investigator" | "nodal" | "citizen";

/* ------------------------------------------------------------------ */
/* Tooltip: fixed-positioned so the scrolling nav cannot clip it.       */
/* Shown on hover and on keyboard focus. Text only; no new behaviour.   */
/* ------------------------------------------------------------------ */
export function Tooltip({
  label,
  side = "right",
  disabled = false,
  className,
  children,
}: {
  label: string;
  side?: "right" | "bottom";
  disabled?: boolean;
  /** Classes for the wrapper, e.g. to hide it together with a responsive-only child. */
  className?: string;
  children: React.ReactNode;
}) {
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);

  const show = (e: React.SyntheticEvent<HTMLElement>) => {
    if (disabled) return;
    const target = (e.currentTarget.firstElementChild as HTMLElement | null) ?? e.currentTarget;
    const r = target.getBoundingClientRect();
    setPos(
      side === "right"
        ? { top: r.top + r.height / 2, left: r.right + 10 }
        : { top: r.bottom + 8, left: r.left + r.width / 2 }
    );
  };
  const hide = () => setPos(null);

  return (
    <span
      className={cn("block", className)}
      onMouseEnter={show}
      onMouseLeave={hide}
      onFocus={show}
      onBlur={hide}
    >
      {children}
      {pos && !disabled && (
        <span
          role="tooltip"
          style={{ top: pos.top, left: pos.left }}
          className={cn(
            "pointer-events-none fixed z-[70] whitespace-nowrap rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs font-semibold text-ink shadow-lg",
            side === "right" ? "-translate-y-1/2" : "-translate-x-1/2"
          )}
        >
          {label}
        </span>
      )}
    </span>
  );
}

/* ------------------------------------------------------------------ */
/* Nav link (moved from (dashboard)/layout.tsx, plus a collapsed mode)  */
/* ------------------------------------------------------------------ */
function NavLink({
  item,
  active,
  collapsed,
  onClick,
}: {
  item: NavItem;
  active: boolean;
  collapsed: boolean;
  onClick?: () => void;
}) {
  const Icon = item.icon;
  return (
    <Tooltip label={item.name} disabled={!collapsed}>
      <Link
        href={item.href}
        onClick={onClick}
        aria-label={collapsed ? item.name : undefined}
        aria-current={active ? "page" : undefined}
        className={cn(
          "relative flex items-center rounded-control text-[15px] transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60",
          collapsed ? "h-11 w-11 mx-auto justify-center" : "gap-3.5 px-3.5 py-2.5",
          active
            ? "bg-surface-3/40 text-accent-text font-semibold shadow-[inset_1px_1px_0px_rgba(255,255,255,0.05)] border-l-2 border-accent"
            : "text-ink-2 hover:text-ink hover:bg-surface-3/20 font-medium"
        )}
      >
        <Icon
          className={cn("w-5 h-5 shrink-0 transition-transform duration-150 active:scale-95", active ? "text-accent-text" : "text-ink-3")}
          strokeWidth={active ? 2.2 : 2}
        />
        {!collapsed && item.name}
      </Link>
    </Tooltip>
  );
}

const PERSONA_LABELS: Record<PersonaType, string> = {
  admin: "Command (Admin)",
  investigator: "Threat Command (Police)",
  nodal: "Financial Defense (Nodal)",
  citizen: "Citizen Protection (User)",
};

/* ------------------------------------------------------------------ */
/* Sidebar body: shared by the desktop rail and the mobile drawer       */
/* ------------------------------------------------------------------ */
export interface SidebarContentProps {
  sections: NavSection[];
  isActive: (href: string) => boolean;
  collapsed: boolean;
  onNavigate?: () => void;
  onLogout: () => void;
  /** Present only for real admin users (same condition as before). */
  persona?: { value: PersonaType; onChange: (p: PersonaType) => void } | null;
  /** Collapsed rail: expand the sidebar (used to reach Persona View). */
  onExpand?: () => void;
}

export function SidebarContent({
  sections,
  isActive,
  collapsed,
  onNavigate,
  onLogout,
  persona,
  onExpand,
}: SidebarContentProps) {
  const selectRef = useRef<HTMLSelectElement>(null);
  const focusPersonaOnExpand = useRef(false);

  // After expanding from the rail's Persona View button, put focus on the select.
  useEffect(() => {
    if (!collapsed && focusPersonaOnExpand.current) {
      focusPersonaOnExpand.current = false;
      selectRef.current?.focus();
    }
  }, [collapsed]);

  return (
    <div className={cn("flex h-full flex-col", collapsed ? "w-[72px]" : "w-full")}>
      {/* Admin Persona View (moved unchanged from (dashboard)/layout.tsx) */}
      {persona &&
        (collapsed ? (
          <div className="py-3 border-b border-line/10">
            <Tooltip label={`Persona View: ${PERSONA_LABELS[persona.value]}`}>
              <button
                type="button"
                onClick={() => {
                  focusPersonaOnExpand.current = true;
                  onExpand?.();
                }}
                aria-label={`Persona View: ${PERSONA_LABELS[persona.value]}. Expand sidebar to switch persona`}
                className="mx-auto flex h-11 w-11 items-center justify-center rounded-control bg-surface-3/30 border border-line/30 text-accent-text hover:bg-surface-3/50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60"
              >
                <Eye className="w-5 h-5" />
              </button>
            </Tooltip>
          </div>
        ) : (
          <div className="px-3.5 pt-3.5 pb-2 border-b border-line/10">
            <div className="p-2.5 rounded-xl bg-surface-3/30 border border-line/30 space-y-1.5">
              <div className="flex items-center justify-between px-0.5">
                <span className="text-[10px] font-bold uppercase tracking-wider text-accent-text flex items-center gap-1">
                  <Eye className="w-3 h-3 text-accent" /> Persona View
                </span>
                <span className="text-[9px] px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-300 font-semibold border border-rose-500/25">
                  ADMIN HQ
                </span>
              </div>
              <div className="relative">
                <select
                  ref={selectRef}
                  value={persona.value}
                  onChange={(e) => persona.onChange(e.target.value as PersonaType)}
                  aria-label="Persona View"
                  className="w-full appearance-none text-xs font-semibold bg-surface border border-line rounded-lg px-2.5 py-2 pr-7 text-ink focus:outline-none focus:border-accent cursor-pointer shadow-sm"
                >
                  <option value="admin" className="bg-surface text-ink">{PERSONA_LABELS.admin}</option>
                  <option value="investigator" className="bg-surface text-ink">{PERSONA_LABELS.investigator}</option>
                  <option value="nodal" className="bg-surface text-ink">{PERSONA_LABELS.nodal}</option>
                  <option value="citizen" className="bg-surface text-ink">{PERSONA_LABELS.citizen}</option>
                </select>
                <ChevronDown className="w-3.5 h-3.5 text-ink-3 absolute right-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
              </div>
            </div>
          </div>
        ))}

      <nav
        aria-label="Main navigation"
        className={cn(
          "flex-1 overflow-y-auto overflow-x-hidden",
          collapsed ? "px-0 py-4 space-y-4" : "px-3.5 py-6 space-y-8"
        )}
      >
        {sections.map((section, i) => (
          <div key={section.label} className={collapsed ? "space-y-1" : "space-y-2.5"}>
            {sections.length > 1 &&
              (collapsed ? (
                i > 0 && <div aria-hidden className="mx-auto mb-3 h-px w-8 bg-line" />
              ) : (
                <p className="px-3.5 text-[11px] font-bold uppercase tracking-[0.16em] text-[#557094]">
                  {section.label}
                </p>
              ))}
            <div className="space-y-1">
              {section.items.map((item) => (
                <NavLink
                  key={`${section.label}-${item.href}`}
                  item={item}
                  active={isActive(item.href)}
                  collapsed={collapsed}
                  onClick={onNavigate}
                />
              ))}
            </div>
          </div>
        ))}
      </nav>

      <div className={cn("border-t border-line/10 bg-surface-2/40", collapsed ? "py-3" : "p-3.5")}>
        <Tooltip label="Sign out" disabled={!collapsed}>
          <button
            type="button"
            onClick={onLogout}
            aria-label={collapsed ? "Sign out" : undefined}
            className={cn(
              "flex items-center rounded-control text-[15px] font-semibold text-[#fb5b5b]/90 hover:text-[#fb5b5b] hover:bg-[#fb5b5b]/10 border border-transparent hover:border-[#fb5b5b]/25 transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#fb5b5b]/50",
              collapsed ? "mx-auto h-11 w-11 justify-center" : "w-full gap-3.5 px-3.5 py-2.5"
            )}
          >
            <LogOut className="w-5 h-5" />
            {!collapsed && "Sign out"}
          </button>
        </Tooltip>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Desktop rail (md and up): sits below the 80px header                */
/* ------------------------------------------------------------------ */
export function DesktopSidebar({
  id,
  collapsed,
  children,
}: {
  id: string;
  collapsed: boolean;
  children: React.ReactNode;
}) {
  return (
    <aside
      id={id}
      aria-label="Sidebar"
      className={cn(
        // z-30: sticky creates a stacking context; keep rail tooltips above page content (header is z-40).
        "hidden md:flex shrink-0 flex-col sticky top-20 z-30 h-[calc(100dvh-5rem)] overflow-hidden bg-surface-2 border-r border-line",
        "transition-[width] duration-200 ease-out motion-reduce:transition-none",
        collapsed ? "w-[72px]" : "w-60"
      )}
    >
      {/* Content is laid out at its final width; the aside clips it while the width animates. */}
      <div className={cn("h-full", collapsed ? "w-[72px]" : "w-60")}>{children}</div>
    </aside>
  );
}

/* ------------------------------------------------------------------ */
/* Mobile off-canvas drawer (below md)                                  */
/* ------------------------------------------------------------------ */
export function MobileSidebarDrawer({
  id,
  open,
  onClose,
  children,
}: {
  id: string;
  open: boolean;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const opener = document.activeElement as HTMLElement | null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    closeRef.current?.focus();

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      // Keep Tab focus inside the open drawer.
      if (e.key === "Tab" && panelRef.current) {
        const items = panelRef.current.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), select, [tabindex]:not([tabindex="-1"])'
        );
        if (!items.length) return;
        const first = items[0];
        const last = items[items.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prevOverflow;
      opener?.focus?.();
    };
  }, [open, onClose]);

  return (
    <div
      className={cn(
        // duration-0: become visible instantly on open (so focus can move in); stay visible 300ms on close for the slide-out.
        "fixed inset-0 z-50 md:hidden transition-[visibility] duration-0",
        open ? "visible" : "invisible delay-300"
      )}
      aria-hidden={!open}
    >
      <div
        className={cn(
          "absolute inset-0 bg-ink/40 transition-opacity duration-300 backdrop-blur-sm",
          open ? "opacity-100" : "opacity-0"
        )}
        onClick={onClose}
      />
      <div
        ref={panelRef}
        id={id}
        role="dialog"
        aria-modal="true"
        aria-label="Navigation menu"
        className={cn(
          "absolute inset-y-0 left-0 w-72 max-w-[85vw] flex flex-col bg-surface-2 border-r border-line shadow-xl transition-transform duration-300 ease-out motion-reduce:transition-none",
          open ? "translate-x-0" : "-translate-x-full"
        )}
      >
        <div className="h-14 shrink-0 flex items-center justify-between px-4 border-b border-line/15">
          <span className="text-[11px] font-bold uppercase tracking-[0.16em] text-ink-3">Menu</span>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Close menu"
            className="p-2 rounded-pill text-ink-3 hover:text-ink hover:bg-surface transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60"
          >
            <X className="w-5 h-5" />
          </button>
        </div>
        <div className="flex-1 min-h-0">{children}</div>
      </div>
    </div>
  );
}

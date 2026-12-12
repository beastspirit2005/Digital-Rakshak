"use client";

import Link from "next/link";
import { Menu, PanelLeftClose, PanelLeftOpen, Search } from "lucide-react";
import { BrandLogo } from "@/components/brand-logo";
import { ThemeToggle } from "@/components/theme-toggle";
import { NotificationBell } from "@/components/notifications/notification-bell";
import { Avatar } from "@/components/ui/avatar";
import { Tooltip } from "@/components/layout/app-sidebar";
import { cn } from "@/lib/utils";

export interface AppHeaderProps {
  /** id of the desktop sidebar / mobile drawer, for aria-controls */
  desktopSidebarId: string;
  mobileDrawerId: string;
  collapsed: boolean;
  onToggleCollapsed: () => void;
  mobileOpen: boolean;
  onOpenMobile: () => void;
  subtitle: string;
  /** Role pill next to the branding; omitted when not provided. */
  badge?: string;
  badgeClass?: string;
  userLabel?: string;
}

/**
 * Global application header for every (dashboard) route.
 * Height is fixed at 80px (h-20): some pages size themselves with calc(100vh - 80px).
 */
export function AppHeader({
  desktopSidebarId,
  mobileDrawerId,
  collapsed,
  onToggleCollapsed,
  mobileOpen,
  onOpenMobile,
  subtitle,
  badge,
  badgeClass,
  userLabel,
}: AppHeaderProps) {
  const toggleLabel = collapsed ? "Expand sidebar" : "Collapse sidebar";

  return (
    <header className="sticky top-0 z-40 h-20 shrink-0 flex items-center justify-between gap-3 pl-3.5 pr-3 sm:pr-6 lg:pr-8 bg-surface-2 border-b border-line shadow-sm">
      <div className="flex items-center gap-2 sm:gap-3 min-w-0">
        {/* Desktop: collapse/expand rail (centred over the 72px rail) */}
        <Tooltip label={toggleLabel} side="bottom" className="hidden md:block">
          <button
            type="button"
            onClick={onToggleCollapsed}
            aria-label={toggleLabel}
            aria-expanded={!collapsed}
            aria-controls={desktopSidebarId}
            className="hidden md:inline-flex h-11 w-11 items-center justify-center rounded-control text-ink-2 hover:text-ink hover:bg-surface-3/30 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60"
          >
            {collapsed ? <PanelLeftOpen className="w-5 h-5" /> : <PanelLeftClose className="w-5 h-5" />}
          </button>
        </Tooltip>

        {/* Mobile: open the off-canvas drawer */}
        <button
          type="button"
          onClick={onOpenMobile}
          aria-label="Open navigation menu"
          aria-expanded={mobileOpen}
          aria-controls={mobileDrawerId}
          className="md:hidden inline-flex h-11 w-11 items-center justify-center rounded-control text-ink-2 hover:text-ink hover:bg-surface-3/30 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60"
        >
          <Menu className="w-5 h-5" />
        </button>

        {/* Digital Rakshak branding (moved from the sidebar; the only instance in the app shell) */}
        <Link
          href="/"
          className="flex items-center gap-2 sm:gap-3 min-w-0 rounded-control focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/60"
        >
          <div className="w-9 h-9 sm:w-11 sm:h-11 rounded-xl sm:rounded-2xl bg-surface border border-line flex items-center justify-center shrink-0">
            <BrandLogo size={26} className="w-[22px] h-[22px] sm:w-[26px] sm:h-[26px]" />
          </div>
          <div className="min-w-0">
            <p className="font-display font-bold text-base sm:text-lg text-ink tracking-tight whitespace-nowrap leading-tight">
              Digital Rakshak
            </p>
            <p className="hidden sm:block text-[9px] text-accent-text tracking-[0.22em] uppercase mt-1 whitespace-nowrap">
              {subtitle}
            </p>
          </div>
        </Link>

        {badge && (
          <span
            className={cn(
              "hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 ml-1 rounded-full text-[10px] font-bold tracking-wider uppercase whitespace-nowrap",
              badgeClass
            )}
          >
            <span className="w-1.5 h-1.5 rounded-full bg-current animate-pulse" />
            {badge}
          </span>
        )}
      </div>

      <div className="flex items-center gap-3 min-w-0">
        {/* Existing search field, unchanged: it has no handler in the current codebase. */}
        <div className="hidden lg:block relative w-[min(24rem,30vw)]">
          <Search className="absolute left-4 top-1/2 -translate-y-1/2 w-[18px] h-[18px] text-ink-3" />
          <input
            type="search"
            placeholder="Search cases, phone numbers, UPI IDs, domains..."
            className="w-full h-11 pl-11 pr-12 bg-surface/60 hover:bg-surface rounded-control text-[15px] text-ink placeholder:text-ink-3 border border-line hover:border-line-focus focus:border-accent focus:bg-surface focus:outline-none transition-all"
          />
          <span className="absolute right-3.5 top-1/2 -translate-y-1/2 text-[10px] font-mono font-semibold px-1.5 py-0.5 rounded bg-line/40 text-ink-3 pointer-events-none">
            ⌘K
          </span>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <ThemeToggle />
          <NotificationBell />
          <Link
            href="/account"
            className="flex items-center gap-3 pl-2.5 border-l border-line hover:opacity-85 transition-opacity group"
            title="My Account & Profile Settings"
          >
            <Avatar name={userLabel} size="sm" className="ring-2 ring-accent/20 group-hover:ring-accent" />
            <span className="hidden xl:block text-[15px] font-semibold text-ink-2 group-hover:text-ink max-w-[12rem] truncate transition-colors">
              {userLabel}
            </span>
          </Link>
        </div>
      </div>
    </header>
  );
}

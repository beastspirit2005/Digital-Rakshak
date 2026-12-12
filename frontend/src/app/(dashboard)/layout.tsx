"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ProtectedRoute } from "@/components/protected-route";
import type { UserRole } from "@/lib/auth-store";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

import {
  Activity,
  Map,
  FileText,
  Settings,
  Bell,
  ShieldAlert,
  Users,
  CheckSquare,
  Network,
  ShieldCheck,
  Building,
  Siren,
  UserCircle,
  Bot,
  LifeBuoy,
  MoreHorizontal,
  Eye,
  CreditCard,
  Building2,
  Sparkles,
  MapPin,
} from "lucide-react";
import { cn } from "@/lib/utils";

import { useAuthStore } from "@/lib/auth-store";
import dynamic from "next/dynamic";

const GlobalChatWidget = dynamic(
  () => import("@/components/global-chat-widget").then((mod) => mod.GlobalChatWidget),
  { ssr: false }
);
import { ToastProvider } from "@/components/ui/toast";
import { useSessionTimeout } from "@/hooks/use-session-timeout";
import { AppHeader } from "@/components/layout/app-header";
import {
  DesktopSidebar,
  MobileSidebarDrawer,
  SidebarContent,
  type NavItem,
  type NavSection,
  type PersonaType,
} from "@/components/layout/app-sidebar";
import { useSidebarCollapsed } from "@/hooks/use-sidebar-collapsed";

export type { NavItem, NavSection };

const DESKTOP_SIDEBAR_ID = "app-sidebar";
const MOBILE_DRAWER_ID = "app-sidebar-drawer";

const adminNavSections: NavSection[] = [
  {
    label: "Tactical Operations",
    items: [
      { name: "Command center", short: "Command", href: "/admin/command-center", icon: Siren },
      { name: "Nationwide surveillance", short: "Surveillance", href: "/admin/victims-map", icon: MapPin },
      { name: "Universal case tracker", short: "Tracker", href: "/admin/tracker", icon: Activity },
      { name: "Incident register", short: "Incidents", href: "/admin/reports", icon: FileText },
      { name: "Official KYC approvals", short: "Approvals", href: "/admin/approvals", icon: CheckSquare },
    ],
  },
  {
    label: "Intelligence & Governance",
    items: [
      { name: "National analytics", short: "Analytics", href: "/admin/intelligence", icon: Network },
      { name: "Misconduct & disputes", short: "Disputes", href: "/admin/disputes", icon: ShieldAlert },
      { name: "AI pipeline health", short: "AI Health", href: "/admin/ai-health", icon: Bot },
    ],
  },
  {
    label: "Platform Management",
    items: [
      { name: "User directory", short: "Users", href: "/admin/users", icon: Users },
      { name: "Enterprise B2B portal", short: "B2B API", href: "/business", icon: Building2 },
      { name: "Platform settings", short: "Settings", href: "/admin/settings", icon: Settings },
      { name: "Support desk", short: "Support", href: "/admin/support", icon: LifeBuoy },
      { name: "My account", short: "Account", href: "/account", icon: UserCircle },
    ],
  },
];

const investigatorNavSections: NavSection[] = [
  {
    label: "Patrol & Tactical Dispatch",
    items: [
      { name: "Investigation workbench", short: "Workbench", href: "/workbench", icon: Siren },
      { name: "Victims proximity radar", short: "Proximity", href: "/police/victims-map", icon: MapPin },
      { name: "Case register & dockets", short: "Cases", href: "/workbench/reports", icon: FileText },
    ],
  },
  {
    label: "Forensics & Intelligence",
    items: [
      { name: "Spatial crime map", short: "Spatial", href: "/workbench/map", icon: Map },
      { name: "Suspect graph explorer", short: "Graph", href: "/workbench/graph", icon: Network },
      { name: "Counterfeit & APK hub", short: "Counterfeit", href: "/workbench/counterfeit", icon: Eye },
      { name: "AI investigation co-pilot", short: "Co-pilot", href: "/copilot", icon: Bot },
    ],
  },
  {
    label: "Duty Station Desk",
    items: [
      { name: "My account & duty station", short: "Duty Station", href: "/account", icon: UserCircle },
      { name: "Investigator SOPs & guide", short: "SOPs", href: "/help", icon: LifeBuoy },
    ],
  },
];

const nodalNavSections: NavSection[] = [
  {
    label: "Fraud Interception & Liens",
    items: [
      { name: "Nodal operations desk", short: "Desk", href: "/banker", icon: Building },
      { name: "Live transaction stream", short: "Stream", href: "/banker/transactions", icon: CreditCard },
    ],
  },
  {
    label: "Institutional Operations",
    items: [
      { name: "Core banking B2B API", short: "B2B API", href: "/business", icon: Building2 },
    ],
  },
  {
    label: "Branch Desk & Compliance",
    items: [
      { name: "My account & branch desk", short: "Branch Desk", href: "/account", icon: UserCircle },
      { name: "RBI compliance manual", short: "Compliance", href: "/help", icon: LifeBuoy },
    ],
  },
];

const citizenNavSections: NavSection[] = [
  {
    label: "Protection & Incidents",
    items: [
      { name: "My cyber reports", short: "Reports", href: "/citizen", icon: FileText },
      { name: "Report cyber fraud", short: "Report", href: "/report", icon: ShieldAlert },
      { name: "Personal Pro shield", short: "Pro Shield", href: "/personal", icon: Sparkles },
    ],
  },
  {
    label: "Awareness & Privacy",
    items: [
      { name: "Scam prevention hub", short: "Prevention", href: "/prevention", icon: ShieldCheck },
      { name: "My account & privacy", short: "Account", href: "/account", icon: UserCircle },
      { name: "Cyber safety helpdesk", short: "Helpdesk", href: "/help", icon: LifeBuoy },
    ],
  },
];

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  useSessionTimeout();
  const pathname = usePathname();
  const router = useRouter();
  const [sidebarOpen, setSidebarOpen] = useState(false); // mobile drawer (not persisted)
  const [personaOverride, setPersonaOverride] = useState<PersonaType | null>(null);
  const { logout, user } = useAuthStore();
  const { collapsed, setCollapsed, toggle: toggleCollapsed } = useSidebarCollapsed(); // desktop rail (persisted)

  const closeDrawer = useCallback(() => setSidebarOpen(false), []);
  const openDrawer = useCallback(() => setSidebarOpen(true), []);

  // Close the mobile drawer on any route change (including back/forward).
  const [drawerPath, setDrawerPath] = useState(pathname);
  if (drawerPath !== pathname) {
    setDrawerPath(pathname);
    setSidebarOpen(false);
  }

  // Close the mobile drawer if the viewport grows to the desktop breakpoint.
  useEffect(() => {
    const mq = window.matchMedia("(min-width: 768px)");
    const onChange = (e: MediaQueryListEvent) => {
      if (e.matches) setSidebarOpen(false);
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const handleLogout = () => {
    logout();
    router.push("/auth/login");
  };

  const activePersona: PersonaType = useMemo(() => {
    if (user?.role !== "admin") {
      if (user?.role === "police" || user?.role === "cyber_cell") return "investigator";
      if (user?.role === "banker" || user?.role === "bank_employee") return "nodal";
      return "citizen";
    }

    if (personaOverride) return personaOverride;

    if (pathname.startsWith("/workbench") || pathname.startsWith("/police") || pathname.startsWith("/copilot")) {
      return "investigator";
    }
    if (pathname.startsWith("/banker")) {
      return "nodal";
    }
    if (pathname.startsWith("/citizen") || pathname.startsWith("/personal")) {
      return "citizen";
    }
    return "admin";
  }, [user?.role, personaOverride, pathname]);

  const handlePersonaChange = (newPersona: PersonaType) => {
    setPersonaOverride(newPersona);
    if (newPersona === "admin" && !pathname.startsWith("/admin")) {
      router.push("/admin/command-center");
    } else if (newPersona === "investigator" && !pathname.startsWith("/workbench") && !pathname.startsWith("/police") && !pathname.startsWith("/copilot")) {
      router.push("/workbench");
    } else if (newPersona === "nodal" && !pathname.startsWith("/banker")) {
      router.push("/banker");
    } else if (newPersona === "citizen" && !pathname.startsWith("/citizen") && !pathname.startsWith("/personal")) {
      router.push("/citizen");
    }
  };

  const roleMetadata = useMemo(() => {
    switch (activePersona) {
      case "admin":
        return {
          subtitle: "National Cyber Command",
          // No role pill for the admin persona (HQ Command badge removed from the header).
        };
      case "investigator":
        return {
          subtitle: "LEA Threat Command",
          badge: "Law Enforcement",
          badgeClass: "bg-indigo-500/10 text-indigo-400 border border-indigo-500/25",
        };
      case "nodal":
        return {
          subtitle: "Financial Cyber Defense",
          badge: "Nodal Desk",
          badgeClass: "bg-amber-500/10 text-amber-400 border border-amber-500/25",
        };
      case "citizen":
      default:
        return {
          subtitle: "Citizen Cyber Protection",
          badge: "Citizen Shield",
          badgeClass: "bg-emerald-500/10 text-emerald-400 border border-emerald-500/25",
        };
    }
  }, [activePersona]);

  let allowedRoles: UserRole[] | undefined;

  if (pathname.startsWith("/admin")) {
    allowedRoles = ["admin"];
  } else if (
    pathname.startsWith("/workbench") ||
    pathname.startsWith("/copilot") ||
    pathname.startsWith("/police")
  ) {
    allowedRoles = ["admin", "police", "cyber_cell"];
  } else if (pathname.startsWith("/banker")) {
    allowedRoles = ["admin", "banker", "bank_employee"];
  } else if (
    pathname.startsWith("/citizen") ||
    pathname.startsWith("/personal")
  ) {
    allowedRoles = ["admin", "citizen"];
  } else if (
    pathname.startsWith("/business")
  ) {
    allowedRoles = ["admin", "banker", "bank_employee"];
  } else if (
    pathname.startsWith("/account") ||
    pathname.startsWith("/report") ||
    pathname.startsWith("/prevention") ||
    pathname.startsWith("/help")
  ) {
    allowedRoles = [
      "admin",
      "citizen",
      "police",
      "cyber_cell",
      "banker",
      "bank_employee",
    ];
  }

  const isProUser = Boolean(user?.is_pro || (user?.role && user.role !== "citizen"));

  const sections = useMemo(() => {
    switch (activePersona) {
      case "investigator":
        return investigatorNavSections;
      case "nodal":
        return nodalNavSections;
      case "citizen":
        return [
          {
            label: "Protection & Incidents",
            items: [
              { name: "My cyber reports", short: "Reports", href: "/citizen", icon: FileText },
              { name: "Report cyber fraud", short: "Report", href: "/report", icon: ShieldAlert },
              { name: "Personal Pro shield", short: "Pro Shield", href: "/personal", icon: Sparkles },
            ],
          },
          {
            label: "Awareness & Privacy",
            items: [
              ...(isProUser
                ? [{ name: "Scam prevention hub", short: "Prevention", href: "/prevention", icon: ShieldCheck }]
                : []),
              { name: "My account & privacy", short: "Account", href: "/account", icon: UserCircle },
              { name: "Cyber safety helpdesk", short: "Helpdesk", href: "/help", icon: LifeBuoy },
            ],
          },
        ];
      case "admin":
      default:
        return adminNavSections;
    }
  }, [activePersona, isProUser]);

  const flatNav = sections.flatMap((s) => s.items);
  const tabItems = flatNav
    .filter((item, i, arr) => arr.findIndex((x) => x.href === item.href) === i)
    .slice(0, 3);

  const isActive = (href: string) => pathname === href;

  // Persona View: admin users only.
  const personaProps =
    user?.role === "admin" ? { value: activePersona, onChange: handlePersonaChange } : null;

  return (
  <ProtectedRoute allowedRoles={allowedRoles}>
    <ToastProvider>
        <div className="min-h-screen bg-bg flex flex-col">
          {/* App header (80px): sidebar toggle, branding, search, theme, notifications, account */}
          <AppHeader
            desktopSidebarId={DESKTOP_SIDEBAR_ID}
            mobileDrawerId={MOBILE_DRAWER_ID}
            collapsed={collapsed}
            onToggleCollapsed={toggleCollapsed}
            mobileOpen={sidebarOpen}
            onOpenMobile={openDrawer}
            subtitle={roleMetadata.subtitle}
            badge={roleMetadata.badge}
            badgeClass={roleMetadata.badgeClass}
            userLabel={user?.full_name || user?.email}
          />

          <div className="flex flex-1 min-w-0">
            {/* desktop sidebar: expanded (240px) or icon rail (72px) */}
            <DesktopSidebar id={DESKTOP_SIDEBAR_ID} collapsed={collapsed}>
              <SidebarContent
                sections={sections}
                isActive={isActive}
                collapsed={collapsed}
                onLogout={handleLogout}
                persona={personaProps}
                onExpand={() => setCollapsed(false)}
              />
            </DesktopSidebar>

            {/* main column */}
            <main className="flex-1 min-w-0 px-4 sm:px-6 lg:px-8 pb-24 md:pb-10 pt-6">
              <div className="max-w-[1600px] mx-auto w-full">{children}</div>
            </main>
          </div>

          {/* mobile off-canvas drawer (always the expanded layout) */}
          <MobileSidebarDrawer id={MOBILE_DRAWER_ID} open={sidebarOpen} onClose={closeDrawer}>
            <SidebarContent
              sections={sections}
              isActive={isActive}
              collapsed={false}
              onNavigate={closeDrawer}
              onLogout={handleLogout}
              persona={personaProps}
            />
          </MobileSidebarDrawer>

          {/* mobile bottom tab bar */}
          <nav className="fixed md:hidden bottom-0 inset-x-0 z-40 bg-surface border-t border-line/50 pb-[env(safe-area-inset-bottom)] shadow-lg backdrop-blur-md">
            <div className="flex h-14">
              {tabItems.map((item) => {
                const Icon = item.icon;
                const active = isActive(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={cn(
                      "flex-1 flex flex-col items-center justify-center gap-1 text-[10px] transition-colors duration-150 relative",
                      active ? "text-accent-text font-bold" : "text-ink-3 font-medium"
                    )}
                  >
                    <Icon className="w-5.5 h-5.5" strokeWidth={active ? 2.2 : 2} />
                    {item.short}
                    {active && <span className="absolute top-0 h-[3px] w-8 rounded-pill bg-accent" />}
                  </Link>
                );
              })}
              <button
                type="button"
                onClick={openDrawer}
                aria-label="More navigation"
                aria-expanded={sidebarOpen}
                aria-controls={MOBILE_DRAWER_ID}
                className="flex-1 flex flex-col items-center justify-center gap-1 text-[10px] text-ink-3 font-medium"
              >
                <MoreHorizontal className="w-5.5 h-5.5" />
                More
              </button>
            </div>
          </nav>

          <GlobalChatWidget />
        </div>
          </ToastProvider>
  </ProtectedRoute>
  );
}
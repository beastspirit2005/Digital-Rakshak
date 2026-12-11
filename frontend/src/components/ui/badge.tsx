import { cn } from "@/lib/utils";

type Tone =
  | "neutral"
  | "success"
  | "warning"
  | "danger"
  | "critical"
  | "info"
  | "lilac"
  | "peach"
  | "accent";

const tones: Record<Tone, string> = {
  neutral: "bg-surface-3/40 text-ink-2 border-line/40",
  success: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-500/20",
  warning: "bg-amber-500/10 text-amber-700 dark:text-amber-400 border-amber-500/25",
  danger: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/25",
  critical: "bg-red-500/10 text-red-700 dark:text-red-400 border-red-500/25 font-semibold",
  info: "bg-blue-500/10 text-blue-700 dark:text-blue-400 border-blue-500/20",
  lilac: "bg-indigo-500/10 text-indigo-700 dark:text-indigo-400 border-indigo-500/20",
  peach: "bg-orange-500/10 text-orange-700 dark:text-orange-400 border-orange-500/20",
  accent: "bg-accent/10 text-accent-text border-accent/25",
};

export function Badge({
  tone = "neutral",
  pill = false,
  className,
  children,
}: {
  tone?: Tone;
  pill?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 px-2 py-0.5 text-xs font-medium whitespace-nowrap border",
        pill ? "rounded-pill" : "rounded-[4px]",
        tones[tone],
        className
      )}
    >
      {children}
    </span>
  );
}

const statusTone: Record<string, Tone> = {
  resolved: "success",
  closed: "success",
  completed: "success",
  investigation_completed: "success",
  "investigation completed": "success",
  approved: "success",
  under_review: "warning",
  pending: "warning",
  analyzing: "warning",
  assigned: "lilac",
  investigating: "lilac",
  submitted: "accent",
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  const key = (status || "").toLowerCase();
  const label = key.replace(/_/g, " ");
  return <Badge tone={statusTone[key] ?? "neutral"} className={cn("capitalize", className)}>{label}</Badge>;
}

const priorityTone: Record<string, Tone> = {
  critical: "danger",
  high: "peach",
  medium: "warning",
  low: "neutral",
};

export function PriorityBadge({ priority }: { priority: string }) {
  const key = (priority || "").toLowerCase();
  return <Badge tone={priorityTone[key] ?? "neutral"} className="capitalize font-mono">{key || "—"}</Badge>;
}
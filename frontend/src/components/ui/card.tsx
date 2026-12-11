import { cn } from "@/lib/utils";

/** Standard raised surface. Premium depth comes from fine borders, subtle shadows, and layered values. */
export function Card({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "rounded-card bg-surface border border-line shadow-card transition-all duration-200 relative overflow-hidden",
        className
      )}
      {...props}
    />
  );
}

/** Recessed intelligence module — sitting clean within cards or on parent surfaces. */
export function Inset({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div 
      className={cn("rounded-control bg-surface-2 border border-line p-4", className)} 
      {...props} 
    />
  );
}

export function CardHeader({
  title,
  sub,
  action,
  className,
}: {
  title: React.ReactNode;
  sub?: React.ReactNode;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex items-start justify-between gap-4 px-5 py-3.5 border-b border-line", className)}>
      <div>
        <h3 className="font-sans font-semibold text-sm sm:text-base text-ink tracking-tight">{title}</h3>
        {sub && <p className="text-xs text-ink-2 mt-0.5">{sub}</p>}
      </div>
      {action}
    </div>
  );
}

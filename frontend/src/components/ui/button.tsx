import { forwardRef } from "react";
import { Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";

type Variant = "primary" | "secondary" | "ghost" | "danger";
type Size = "sm" | "md" | "lg";

const variants: Record<Variant, string> = {
  primary:
    "bg-accent text-accent-ink hover:bg-accent-hover active:bg-accent-hover font-medium border border-accent-hover/30 shadow-xs",
  secondary:
    "bg-surface text-ink hover:bg-surface-2 active:bg-surface-3 border border-line shadow-xs font-medium",
  ghost: "text-ink-2 hover:bg-surface-2 hover:text-ink active:bg-surface-3 font-medium",
  danger: "bg-danger text-white hover:bg-danger/90 active:bg-danger/95 border border-danger/80 shadow-xs font-medium",
};

const sizes: Record<Size, string> = {
  sm: "h-8 px-3 text-xs gap-1.5 rounded-control",
  md: "h-9 px-3.5 text-sm gap-2 rounded-control",
  lg: "h-10 px-4 text-sm gap-2 rounded-control",
};

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  loading?: boolean;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", loading, className, children, disabled, ...props },
  ref
) {
  return (
    <button
      ref={ref}
      disabled={disabled || loading}
      className={cn(
        "inline-flex items-center justify-center font-semibold",
        "transition-all duration-150 ease-out cursor-pointer select-none",
        "active:scale-[0.98] disabled:opacity-40 disabled:pointer-events-none",
        variants[variant],
        sizes[size],
        className
      )}
      {...props}
    >
      {loading && <Loader2 className="w-4 h-4 animate-spin" />}
      {children}
    </button>
  );
});
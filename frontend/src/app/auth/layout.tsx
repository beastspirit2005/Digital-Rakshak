import Link from "next/link";
import { ThemeToggle } from "@/components/theme-toggle";
import { BrandIdentity } from "@/components/brand-identity";

export default function AuthLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="min-h-screen bg-bg relative flex flex-col overflow-x-hidden text-ink">
      {/* Top brand header */}
      <header className="relative w-full flex items-center justify-between px-6 md:px-12 py-5 z-20 border-b border-line">
        <Link href="/" className="transition-transform duration-200 active:scale-[0.98]">
          <BrandIdentity/>
        </Link>
        <ThemeToggle />
      </header>

      {/* Centered Auth Card Container */}
      <main className="flex-1 relative z-10 flex items-center justify-center px-4 sm:px-6 py-10 md:py-14">
        <div className="w-full max-w-[500px]">
          <div className="w-full rounded-modal p-6 sm:p-10 relative overflow-hidden bg-surface border border-line shadow-card">
            {children}
          </div>
        </div>
      </main>
    </div>
  );
}
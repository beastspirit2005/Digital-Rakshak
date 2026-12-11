import { RakshakPageLoader } from "@/components/ui/rakshak-page-loader";

/**
 * Contained Suspense fallback rendered inside the centered auth card layout.
 */
export default function AuthRouteLoading() {
  return (
    <RakshakPageLoader
      statusLabel="Preparing Identity Verification"
      subtitle="INITIALIZING ZERO-TRUST AUTHENTICATION"
      variant="auto"
      mode="contained"
      className="min-h-[340px]"
    />
  );
}

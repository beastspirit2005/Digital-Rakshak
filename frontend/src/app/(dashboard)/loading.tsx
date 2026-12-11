import { RakshakPageLoader } from "@/components/ui/rakshak-page-loader";

/**
 * Contained Suspense fallback for authenticated role workspaces inside (dashboard).
 */
export default function DashboardRouteLoading() {
  return (
    <RakshakPageLoader
      statusLabel="Loading Command Workspace"
      subtitle="ESTABLISHING ROLE-SCOPED TELEMETRY"
      variant="auto"
      mode="contained"
      className="min-h-[65vh]"
    />
  );
}

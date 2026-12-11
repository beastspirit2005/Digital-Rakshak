import { RakshakPageLoader } from "@/components/ui/rakshak-page-loader";

/**
 * Dark-canvas Suspense fallback for public portal routes under (public).
 */
export default function PublicRouteLoading() {
  return (
    <RakshakPageLoader
      statusLabel="Securing Public Intelligence Portal"
      subtitle="VERIFYING PUBLIC ROUTE INTEGRITY"
      variant="dark"
      mode="contained"
      className="min-h-[70vh]"
    />
  );
}

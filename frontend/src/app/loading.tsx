import { RakshakPageLoader } from "@/components/ui/rakshak-page-loader";

/**
 * Root App Router Suspense fallback rendered during initial segment streaming.
 */
export default function RootLoading() {
  return (
    <RakshakPageLoader
      statusLabel="Initializing Digital Rakshak"
      subtitle="SYNCHRONIZING SOVEREIGN INTERFACE"
      variant="auto"
      mode="fullscreen"
    />
  );
}

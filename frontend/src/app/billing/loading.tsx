import { RakshakPageLoader } from "@/components/ui/rakshak-page-loader";

/**
 * Full-viewport Suspense fallback for standalone billing and invoice routes.
 */
export default function BillingRouteLoading() {
  return (
    <RakshakPageLoader
      statusLabel="Loading Billing Ledger"
      subtitle="RETRIEVING INSTITUTIONAL INVOICE RECORDS"
      variant="auto"
      mode="fullscreen"
    />
  );
}

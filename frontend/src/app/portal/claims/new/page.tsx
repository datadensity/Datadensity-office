"use client";

import { ClaimForm } from "@/components/portal/claim-form";
import { PortalGate } from "@/components/portal/portal-gate";

/** An employee claims back money they spent on work (D-049). */
export default function NewClaimPage() {
  return <PortalGate>{(me) => <ClaimForm me={me} />}</PortalGate>;
}

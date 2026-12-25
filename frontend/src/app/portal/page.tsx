"use client";

import { PortalGate } from "@/components/portal/portal-gate";
import { PortalHome } from "@/components/portal/portal-home";

/** Sign-in, or the employee's home once signed in (D-049). */
export default function PortalPage() {
  return <PortalGate>{(me) => <PortalHome me={me} />}</PortalGate>;
}

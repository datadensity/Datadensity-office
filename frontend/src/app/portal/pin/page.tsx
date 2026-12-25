"use client";

import { ChangePin } from "@/components/portal/change-pin";
import { PortalGate } from "@/components/portal/portal-gate";

export default function ChangePinPage() {
  return <PortalGate>{() => <ChangePin />}</PortalGate>;
}

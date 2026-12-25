"use client";

import type { ReactNode } from "react";
import { Loading } from "@/components/ui/loading";
import type { PortalMe } from "@/lib/api/portal";
import { PortalFrame } from "./portal-frame";
import { PortalProblem } from "./portal-problem";
import { PortalSignIn } from "./sign-in";
import { usePortalMe } from "./use-portal-me";

/** Shows sign-in until the employee is signed in, then the page inside the portal frame. */
export function PortalGate({ children }: { children: (me: PortalMe) => ReactNode }) {
  const { me, signedOut, error, reload } = usePortalMe();
  if (signedOut) return <PortalSignIn onSignedIn={() => void reload()} />;
  if (error) return <PortalProblem error={error} />;
  if (!me) return <Loading />;
  return <PortalFrame me={me}>{children(me)}</PortalFrame>;
}

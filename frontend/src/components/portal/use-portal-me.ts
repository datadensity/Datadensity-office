"use client";

import { ApiError } from "@/lib/api/client";
import { portalApi, type PortalMe } from "@/lib/api/portal";
import { useResource } from "@/lib/use-resource";

/** The signed-in employee; `signedOut` when the portal session is missing or over. */
export function usePortalMe(): {
  me: PortalMe | null;
  signedOut: boolean;
  error: unknown;
  reload: () => Promise<void>;
} {
  const me = useResource(() => portalApi.me(), "portal:me");
  const signedOut = me.error instanceof ApiError && me.error.status === 401;
  return { me: me.data, signedOut, error: signedOut ? null : me.error, reload: me.reload };
}

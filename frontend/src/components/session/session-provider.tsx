"use client";

import { usePathname, useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Loading } from "@/components/ui/loading";
import { getMe, logout, type Me, type User } from "@/lib/api/auth";
import { ApiError } from "@/lib/api/client";
import type { Organization } from "@/lib/api/organizations";

interface SessionValue {
  user: User;
  organizations: Organization[];
  /** The organisation being worked on. Multi-organisation switching comes later. */
  organization: Organization | null;
  refresh: () => Promise<void>;
  signOut: () => Promise<void>;
}

const SessionContext = createContext<SessionValue | null>(null);

type State = { kind: "loading" } | { kind: "ready"; me: Me } | { kind: "error"; message: string };

interface SessionProviderProps {
  children: ReactNode;
  /** Send users without an organisation to onboarding. */
  requireOrganization?: boolean;
}

/**
 * Loads the signed-in user once and shares it with everything below.
 * The backend is the authority: a 401 sends the browser to /login.
 */
export function SessionProvider({ children, requireOrganization = true }: SessionProviderProps) {
  const router = useRouter();
  const pathname = usePathname();
  const [state, setState] = useState<State>({ kind: "loading" });

  const load = useCallback(async () => {
    try {
      setState({ kind: "ready", me: await getMe() });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace(`/login?${new URLSearchParams({ next: pathname })}`);
        return;
      }
      setState({
        kind: "error",
        message: err instanceof Error ? err.message : "Could not load your account.",
      });
    }
  }, [router, pathname]);

  useEffect(() => {
    // Fetching on mount is the point of this provider; setState happens after the await.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const needsOnboarding =
    requireOrganization && state.kind === "ready" && state.me.organizations.length === 0;

  useEffect(() => {
    if (needsOnboarding) router.replace("/onboarding");
  }, [needsOnboarding, router]);

  const value = useMemo<SessionValue | null>(() => {
    if (state.kind !== "ready") return null;
    return {
      user: state.me.user,
      organizations: state.me.organizations,
      organization: state.me.organizations[0] ?? null,
      refresh: load,
      signOut: async () => {
        await logout().catch(() => undefined);
        router.replace("/login");
      },
    };
  }, [state, load, router]);

  if (state.kind === "error") {
    return (
      <div className="mx-auto flex max-w-md flex-1 flex-col justify-center gap-4 px-6 py-24">
        <Alert tone="negative">{state.message}</Alert>
        <Button variant="secondary" onClick={() => void load()}>
          Try again
        </Button>
      </div>
    );
  }
  if (!value || needsOnboarding) return <Loading />;

  return <SessionContext value={value}>{children}</SessionContext>;
}

export function useSession(): SessionValue {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession must be used inside <SessionProvider>");
  return session;
}

/** For pages that only make sense with an organisation (guaranteed by the provider). */
export function useOrganization(): Organization {
  const { organization } = useSession();
  if (!organization) throw new Error("No organisation in session");
  return organization;
}

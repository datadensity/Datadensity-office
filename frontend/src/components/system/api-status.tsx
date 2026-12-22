"use client";

import { useEffect, useState } from "react";
import { cn } from "@/lib/cn";
import { getLiveness, type Liveness } from "@/lib/api/health";

type State = { kind: "checking" } | { kind: "up"; info: Liveness } | { kind: "down" };

const POLL_MS = 30_000;

/** Small indicator showing whether the backend API is reachable. */
export function ApiStatus() {
  const [state, setState] = useState<State>({ kind: "checking" });

  useEffect(() => {
    let cancelled = false;
    const check = () =>
      getLiveness()
        .then((info) => !cancelled && setState({ kind: "up", info }))
        .catch(() => !cancelled && setState({ kind: "down" }));

    check();
    const timer = setInterval(check, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);

  const label =
    state.kind === "up"
      ? `API v${state.info.version} · ${state.info.environment}`
      : state.kind === "down"
        ? "API unreachable"
        : "Checking API";

  return (
    <div className="flex items-center gap-2 text-[11px] text-muted" role="status">
      <span
        aria-hidden
        className={cn(
          "h-1.5 w-1.5",
          state.kind === "up" && "bg-positive",
          state.kind === "down" && "bg-negative",
          state.kind === "checking" && "bg-faint",
        )}
      />
      {label}
    </div>
  );
}

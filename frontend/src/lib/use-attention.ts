"use client";

import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { financeApi, type Attention } from "@/lib/api/finance";

/** Each count reads spreadsheet tabs, so navigation refreshes it at most this often. */
const MIN_GAP_MS = 20_000;
const EVERY_MS = 120_000;

/**
 * Counts for the sidebar: approvals waiting, Inbox items to review.
 * Refreshed on navigation (throttled), when the window regains focus, and on a
 * slow timer. Errors (e.g. no spreadsheet yet) simply show no counts.
 */
export function useAttention(organizationId: string | null): Attention | null {
  const pathname = usePathname();
  const [attention, setAttention] = useState<Attention | null>(null);
  const last = useRef(0);

  /** The request to make now, or null when the last one was too recent. */
  const request = useCallback(
    (force: boolean): Promise<Attention | null> | null => {
      if (!organizationId) return null;
      const now = Date.now();
      if (!force && now - last.current < MIN_GAP_MS) return null;
      last.current = now;
      return financeApi.attention(organizationId).catch(() => null);
    },
    [organizationId],
  );

  // Not cancelled on cleanup: a throttled re-run would otherwise drop the only
  // request in flight (React runs effects twice in development).
  useEffect(() => {
    void request(false)?.then(setAttention);
  }, [request, pathname]);

  useEffect(() => {
    const update = (force: boolean) => void request(force)?.then(setAttention);
    const onFocus = () => update(false);
    const timer = setInterval(() => update(true), EVERY_MS);
    window.addEventListener("focus", onFocus);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [request]);

  return organizationId ? attention : null;
}

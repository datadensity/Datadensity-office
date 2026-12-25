"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { portalApi, type PortalMe } from "@/lib/api/portal";

/** Header for signed-in portal pages: company, who is signed in, sign out. */
export function PortalFrame({ me, children }: { me: PortalMe; children: ReactNode }) {
  async function signOut() {
    await portalApi.signOut().catch(() => null);
    // A full load on purpose, so nothing of this employee stays in the page's memory.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/portal");
  }

  return (
    <div className="flex flex-col gap-10">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-line pb-5">
        <Link href="/portal" className="flex flex-col gap-1">
          <span className="text-[11px] uppercase tracking-[0.2em] text-accent">
            {me.organization}
          </span>
          <span className="text-[13px] text-muted">Employee portal</span>
        </Link>
        <div className="flex items-center gap-4 text-[13px]">
          <span className="text-right">
            <span className="block text-fg">{me.name}</span>
            <span className="block font-mono text-[11px] text-faint">{me.employee_code}</span>
          </span>
          <button
            type="button"
            onClick={() => void signOut()}
            className="border border-line-strong px-3 py-1.5 text-[12px] text-muted transition-colors hover:border-fg hover:text-fg"
          >
            Sign out
          </button>
        </div>
      </header>
      {children}
    </div>
  );
}

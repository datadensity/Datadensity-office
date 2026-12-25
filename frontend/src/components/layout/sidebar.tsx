"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { cn } from "@/lib/cn";
import { GROUPS, SECTIONS, type Section, type SectionGroup, type SectionId } from "@/lib/navigation";
import { useAttention } from "@/lib/use-attention";
import { useSession } from "@/components/session/session-provider";
import { ApiStatus } from "@/components/system/api-status";
import { canManage } from "@/lib/api/organizations";
import { AccountMenu } from "./account-menu";
import { Brand } from "./brand";

const STORAGE_KEY = "lp.nav.closed";

function isActive(pathname: string, href: string) {
  return pathname === href || pathname.startsWith(`${href}/`);
}

/**
 * Vertical navigation on desktop, with Finance and HR as collapsible groups;
 * a flat horizontal strip on small screens.
 */
export function Sidebar() {
  const pathname = usePathname();
  const { organization } = useSession();
  const attention = useAttention(organization?.id ?? null);
  const manager = organization ? canManage(organization.role) : false;
  const sections = SECTIONS.filter((s) => manager || !s.managersOnly);
  const counts: Partial<Record<SectionId, number>> = {
    approvals: attention?.approvals,
    inbox: attention?.inbox,
    reimbursements: attention?.reimbursements,
  };
  const [closed, setClosed] = useState<SectionGroup[]>([]);

  // Remember which groups were closed (read after mount: no SSR mismatch).
  useEffect(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]") as SectionGroup[];
      // eslint-disable-next-line react-hooks/set-state-in-effect -- one read of saved state
      if (Array.isArray(saved)) setClosed(saved);
    } catch {
      // ignore a damaged value
    }
  }, []);

  function toggle(group: SectionGroup) {
    setClosed((now) => {
      const next = now.includes(group) ? now.filter((g) => g !== group) : [...now, group];
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      return next;
    });
  }

  const top = sections.filter((s) => !s.group && sections.indexOf(s) < firstGrouped(sections));
  const bottom = sections.filter((s) => !s.group && !top.includes(s));
  let n = 0;
  const item = (s: Section) => (
    <Item key={s.id} section={s} index={++n} pathname={pathname} count={counts[s.id]} />
  );

  return (
    <aside className="flex min-w-0 shrink-0 flex-col border-b border-line bg-ink md:sticky md:top-0 md:h-screen md:w-60 md:border-b-0 md:border-r">
      <div className="flex h-16 items-center px-5 md:border-b md:border-line">
        <Brand />
      </div>

      <nav
        aria-label="Main"
        className="min-w-0 overflow-x-auto md:flex-1 md:overflow-y-auto md:py-4"
      >
        <ul className="flex md:flex-col">
          {top.map(item)}
          {GROUPS.map((g) => {
            const members = sections.filter((s) => s.group === g.id);
            if (members.length === 0) return null;
            const here = members.some((s) => isActive(pathname, s.href));
            const open = here || !closed.includes(g.id);
            const waiting = members.reduce((sum, s) => sum + (counts[s.id] ?? 0), 0);
            return (
              <li key={g.id} className="contents md:mt-3 md:block">
                <button
                  type="button"
                  onClick={() => toggle(g.id)}
                  disabled={here}
                  aria-expanded={open}
                  aria-controls={`nav-${g.id}`}
                  className="hidden h-9 w-full items-center gap-2 px-5 text-[10px] uppercase tracking-[0.2em] text-faint transition-colors hover:text-fg disabled:cursor-default disabled:hover:text-faint md:flex"
                >
                  <span
                    aria-hidden
                    className={cn(
                      "inline-block h-0 w-0 border-y-[4px] border-l-[5px] border-y-transparent border-l-current transition-transform",
                      open && "rotate-90",
                    )}
                  />
                  {g.label}
                  {!open && waiting > 0 && (
                    <span className="ml-auto min-w-5 border border-accent/60 px-1 text-center text-[10px] tabular-nums text-accent">
                      {waiting}
                    </span>
                  )}
                </button>
                <ul id={`nav-${g.id}`} className={cn("contents md:block", !open && "md:hidden")}>
                  {members.map(item)}
                </ul>
              </li>
            );
          })}
          {bottom.length > 0 && <li aria-hidden className="hidden md:mt-3 md:block" />}
          {bottom.map(item)}
        </ul>
      </nav>

      <div className="hidden flex-col gap-5 border-t border-line px-5 py-5 md:flex">
        <AccountMenu />
        <ApiStatus />
      </div>
    </aside>
  );
}

/** Position of the first grouped section: ungrouped ones before it go on top. */
function firstGrouped(sections: Section[]): number {
  const i = sections.findIndex((s) => s.group);
  return i === -1 ? sections.length : i;
}

function Item({
  section,
  index,
  pathname,
  count,
}: {
  section: Section;
  index: number;
  pathname: string;
  count?: number;
}) {
  const active = isActive(pathname, section.href);
  return (
    <li>
      <Link
        href={section.href}
        aria-current={active ? "page" : undefined}
        className={cn(
          "flex h-10 items-center gap-4 whitespace-nowrap border-b-2 px-5 text-[13px] transition-colors md:border-b-0 md:border-l-2",
          active
            ? "border-accent bg-raised text-fg"
            : "border-transparent text-muted hover:bg-surface hover:text-fg",
        )}
      >
        <span className={cn("hidden text-[10px] md:inline", active ? "text-accent" : "text-faint")}>
          {String(index).padStart(2, "0")}
        </span>
        {section.label}
        {Boolean(count) && (
          <span
            className="ml-auto min-w-5 border border-accent/60 px-1 text-center text-[10px] tabular-nums text-accent"
            aria-label={`${count} waiting`}
          >
            {count}
          </span>
        )}
      </Link>
    </li>
  );
}

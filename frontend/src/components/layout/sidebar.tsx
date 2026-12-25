"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/cn";
import { SECTIONS, type SectionId } from "@/lib/navigation";
import { useAttention } from "@/lib/use-attention";
import { useSession } from "@/components/session/session-provider";
import { canManage } from "@/lib/api/organizations";
import { ApiStatus } from "@/components/system/api-status";
import { AccountMenu } from "./account-menu";
import { Brand } from "./brand";

function isActive(pathname: string, href: string) {
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** Vertical navigation on desktop; a horizontal strip on small screens. */
export function Sidebar() {
  const pathname = usePathname();
  const { organization } = useSession();
  const attention = useAttention(organization?.id ?? null);
  const manager = organization ? canManage(organization.role) : false;
  const sections = SECTIONS.filter((s) => manager || !s.managersOnly);
  const counts: Partial<Record<SectionId, number>> = {
    approvals: attention?.approvals,
    inbox: attention?.inbox,
  };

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
          {sections.map((section, index) => {
            const active = isActive(pathname, section.href);
            return (
              <li key={section.id}>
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
                  <span
                    className={cn(
                      "hidden text-[10px] md:inline",
                      active ? "text-accent" : "text-faint",
                    )}
                  >
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  {section.label}
                  {Boolean(counts[section.id]) && (
                    <span
                      className="ml-auto min-w-5 border border-accent/60 px-1 text-center text-[10px] tabular-nums text-accent"
                      aria-label={`${counts[section.id]} waiting`}
                    >
                      {counts[section.id]}
                    </span>
                  )}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      <div className="hidden flex-col gap-5 border-t border-line px-5 py-5 md:flex">
        <AccountMenu />
        <ApiStatus />
      </div>
    </aside>
  );
}

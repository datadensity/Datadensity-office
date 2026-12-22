import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

interface PanelProps {
  title?: string;
  action?: ReactNode;
  className?: string;
  children: ReactNode;
}

/** A bordered content block. The basic unit of every screen. */
export function Panel({ title, action, className, children }: PanelProps) {
  return (
    <section className={cn("border border-line bg-surface", className)}>
      {title && (
        <header className="flex h-11 items-center justify-between border-b border-line px-5">
          <h2 className="text-[11px] uppercase tracking-[0.18em] text-muted">{title}</h2>
          {action}
        </header>
      )}
      <div className="p-5">{children}</div>
    </section>
  );
}

import type { ReactNode } from "react";

interface EmptyStateProps {
  title: string;
  description: string;
  action?: ReactNode;
}

export function EmptyState({ title, description, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-start gap-4 border border-dashed border-line-strong px-8 py-14">
      <span className="h-px w-8 bg-accent" aria-hidden />
      <h3 className="text-lg text-fg">{title}</h3>
      <p className="max-w-md text-[13px] leading-relaxed text-muted">{description}</p>
      {action}
    </div>
  );
}

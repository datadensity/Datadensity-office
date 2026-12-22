import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/cn";

const control =
  "h-10 w-full border border-line-strong bg-ink px-3 text-[14px] text-fg outline-none " +
  "transition-colors placeholder:text-faint focus:border-accent disabled:opacity-50";

interface FieldProps {
  label: string;
  htmlFor: string;
  hint?: string;
  error?: string;
  children: ReactNode;
}

export function Field({ label, htmlFor, hint, error, children }: FieldProps) {
  return (
    <div className="flex flex-col gap-2">
      <label htmlFor={htmlFor} className="text-[11px] uppercase tracking-[0.16em] text-muted">
        {label}
      </label>
      {children}
      {error ? (
        <p className="text-[12px] text-negative">{error}</p>
      ) : (
        hint && <p className="text-[12px] text-faint">{hint}</p>
      )}
    </div>
  );
}

export function Input({ className, ...props }: ComponentProps<"input">) {
  return <input className={cn(control, className)} {...props} />;
}

export function Select({ className, ...props }: ComponentProps<"select">) {
  return <select className={cn(control, className)} {...props} />;
}

export function Textarea({ className, ...props }: ComponentProps<"textarea">) {
  return <textarea className={cn(control, "h-auto min-h-20 py-2 leading-relaxed", className)} {...props} />;
}

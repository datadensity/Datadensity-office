import type { ComponentProps, ReactNode } from "react";
import { cn } from "@/lib/cn";

/** Hairline table primitives. Put the row's main link in its first cell. */
export function Table({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <div className={cn("overflow-x-auto border border-line", className)}>
      <table className="w-full border-collapse text-left text-[13px]">{children}</table>
    </div>
  );
}

export function Th({ className, align, ...props }: ComponentProps<"th"> & { align?: "right" }) {
  return (
    <th
      className={cn(
        "h-10 whitespace-nowrap border-b border-line bg-surface px-4 text-[10px] font-normal uppercase tracking-[0.16em] text-faint",
        align === "right" && "text-right",
        className,
      )}
      {...props}
    />
  );
}

export function Td({ className, align, ...props }: ComponentProps<"td"> & { align?: "right" }) {
  return (
    <td
      className={cn(
        "h-12 border-b border-line px-4 align-middle",
        align === "right" && "text-right tabular-nums",
        className,
      )}
      {...props}
    />
  );
}

export function Tr({ className, ...props }: ComponentProps<"tr">) {
  return (
    <tr
      className={cn("transition-colors last:[&>td]:border-b-0 hover:bg-surface", className)}
      {...props}
    />
  );
}

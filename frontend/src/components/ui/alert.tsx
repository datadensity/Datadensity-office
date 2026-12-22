import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

type Tone = "neutral" | "positive" | "negative";

const tones: Record<Tone, string> = {
  neutral: "border-l-line-strong text-muted",
  positive: "border-l-positive text-fg",
  negative: "border-l-negative text-fg",
};

/** Inline message with a coloured left rule. */
export function Alert({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <div
      role={tone === "negative" ? "alert" : "status"}
      className={cn("border border-line border-l-2 bg-surface px-4 py-3 text-[13px]", tones[tone])}
    >
      {children}
    </div>
  );
}

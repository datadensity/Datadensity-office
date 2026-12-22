interface StatProps {
  label: string;
  value: string;
  hint?: string;
}

/** A single headline figure. Use inside a bordered grid (see dashboard). */
export function Stat({ label, value, hint }: StatProps) {
  return (
    <div className="flex flex-col gap-3 bg-surface p-5">
      <span className="text-[11px] uppercase tracking-[0.18em] text-muted">{label}</span>
      <span className="text-3xl tabular-nums text-fg">{value}</span>
      {hint && <span className="text-[12px] text-faint">{hint}</span>}
    </div>
  );
}

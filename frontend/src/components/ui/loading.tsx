/** Full-area placeholder while something essential loads. */
export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div
      className="flex min-h-[50vh] flex-1 flex-col items-center justify-center gap-4"
      role="status"
    >
      <span className="h-px w-12 animate-pulse bg-accent" aria-hidden />
      <span className="text-[11px] uppercase tracking-[0.2em] text-muted">{label}</span>
    </div>
  );
}

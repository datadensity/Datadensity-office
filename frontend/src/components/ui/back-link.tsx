import Link from "next/link";

export function BackLink({ href, children }: { href: string; children: string }) {
  return (
    <Link
      href={href}
      className="inline-flex items-center gap-2 text-[12px] uppercase tracking-[0.16em] text-muted transition-colors hover:text-fg"
    >
      <span aria-hidden>←</span>
      {children}
    </Link>
  );
}

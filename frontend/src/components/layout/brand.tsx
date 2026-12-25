import Link from "next/link";

export function Brand({ href = "/dashboard" }: { href?: string }) {
  return (
    <Link href={href} className="flex items-center gap-3" aria-label="Datadensity office home">
      <span className="grid h-7 w-7 place-items-center bg-accent text-[15px] font-bold text-ink">D</span>
      <span className="text-[15px] font-medium tracking-tight text-fg">Datadensity office</span>
    </Link>
  );
}

import Link from "next/link";
import type { ComponentProps } from "react";
import { cn } from "@/lib/cn";

type Variant = "primary" | "secondary" | "ghost" | "danger";

const base =
  "inline-flex h-9 items-center justify-center gap-2 px-4 text-[13px] tracking-wide " +
  "transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40 " +
  "aria-disabled:pointer-events-none aria-disabled:opacity-40";

const variants: Record<Variant, string> = {
  primary: "bg-accent text-ink hover:bg-accent-hover",
  secondary: "border border-line-strong text-fg hover:border-fg",
  ghost: "text-muted hover:text-fg",
  danger: "border border-negative/50 text-negative hover:border-negative",
};

/** Button styling for elements that are not <button>, e.g. a plain <a>. */
export function buttonClass(variant: Variant = "primary", className?: string): string {
  return cn(base, variants[variant], className);
}

interface ButtonProps extends ComponentProps<"button"> {
  variant?: Variant;
}

export function Button({ variant = "primary", className, type = "button", ...props }: ButtonProps) {
  return <button type={type} className={buttonClass(variant, className)} {...props} />;
}

interface ButtonLinkProps extends ComponentProps<typeof Link> {
  variant?: Variant;
}

/** In-app navigation styled as a button. For API redirects use <a className={buttonClass()}>. */
export function ButtonLink({ variant = "primary", className, ...props }: ButtonLinkProps) {
  return <Link className={buttonClass(variant, className)} {...props} />;
}

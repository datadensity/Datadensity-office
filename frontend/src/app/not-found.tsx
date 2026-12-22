import { ButtonLink } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-6 px-6 text-center">
      <span className="text-[11px] uppercase tracking-[0.2em] text-accent">Error 404</span>
      <h1 className="text-3xl">This page does not exist.</h1>
      <ButtonLink href="/dashboard" variant="secondary">
        Back to overview
      </ButtonLink>
    </main>
  );
}

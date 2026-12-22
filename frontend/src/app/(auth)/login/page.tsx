import type { Metadata } from "next";
import { Suspense } from "react";
import { LoginPanel } from "./_components/login-panel";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <div className="w-full max-w-sm border border-line bg-surface">
      <div className="flex flex-col gap-3 border-b border-line p-8">
        <span className="text-[11px] uppercase tracking-[0.2em] text-accent">Sign in</span>
        <h1 className="text-2xl">Your finance copilot.</h1>
        <p className="text-[13px] leading-relaxed text-muted">
          Invoices, bills and receipts become proposed records. Nothing is recorded until you
          approve it.
        </p>
      </div>
      <div className="p-8">
        {/* Reads ?next and ?error, so it renders on the client. */}
        <Suspense fallback={<div className="h-9" />}>
          <LoginPanel />
        </Suspense>
      </div>
    </div>
  );
}

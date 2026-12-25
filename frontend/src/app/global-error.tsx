"use client";

import "./globals.css";

/** The root layout itself failed. Renders its own document (no app shell). */
export default function GlobalError({ retry }: { error: unknown; retry: () => void }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-ink text-fg">
        <title>Datadensity office</title>
        <main className="flex min-h-screen flex-col items-center justify-center gap-6 px-6 text-center">
          <span className="text-[11px] uppercase tracking-[0.2em] text-accent">Datadensity office</span>
          <h1 className="text-3xl">Something went wrong.</h1>
          <p className="text-[13px] text-muted">Nothing you saved is lost.</p>
          <button
            type="button"
            onClick={() => retry()}
            className="h-9 border border-line px-5 text-[13px] hover:border-accent"
          >
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}

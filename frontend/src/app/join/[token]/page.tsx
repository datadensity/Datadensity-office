import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { JoinForm } from "./_components/join-form";

export const metadata: Metadata = {
  title: "Join the team",
  // The link is personal: keep it out of search engines and other sites' logs.
  robots: { index: false, follow: false },
  referrer: "no-referrer",
};

/** The onboarding form a new employee opens from their one-time link (D-048). Public. */
export default function JoinPage({ params }: PageProps<"/join/[token]">) {
  return (
    <div className="flex min-h-screen flex-col">
      <main className="mx-auto w-full max-w-2xl flex-1 px-5 py-10 md:py-16">
        <Suspense fallback={<Loading />}>
          {params.then(({ token }) => (
            <JoinForm token={token} />
          ))}
        </Suspense>
      </main>
      <footer className="border-t border-line px-5 py-5 text-center text-[11px] text-faint">
        Your details are sent securely to your employer through Datadensity office.
      </footer>
    </div>
  );
}

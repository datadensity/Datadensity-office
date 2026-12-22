import type { Metadata } from "next";
import { Suspense } from "react";
import { SessionProvider } from "@/components/session/session-provider";
import { Loading } from "@/components/ui/loading";
import { OnboardingFlow } from "./_components/onboarding-flow";

export const metadata: Metadata = { title: "Set up" };

export default function OnboardingPage() {
  return (
    <SessionProvider requireOrganization={false}>
      <Suspense fallback={<Loading />}>
        <OnboardingFlow />
      </Suspense>
    </SessionProvider>
  );
}

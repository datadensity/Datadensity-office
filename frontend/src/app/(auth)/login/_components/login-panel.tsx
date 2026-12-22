"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect } from "react";
import { Alert } from "@/components/ui/alert";
import { buttonClass } from "@/components/ui/button";
import { getMe, googleLoginUrl } from "@/lib/api/auth";
import { oauthErrorMessage } from "@/lib/oauth-errors";

function safeNext(value: string | null): string {
  return value && value.startsWith("/") && !value.startsWith("//") ? value : "/dashboard";
}

export function LoginPanel() {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const error = oauthErrorMessage(params.get("error"));

  // Already signed in? Skip the page.
  useEffect(() => {
    getMe()
      .then(() => router.replace(next))
      .catch(() => undefined);
  }, [router, next]);

  return (
    <div className="flex flex-col gap-4">
      {error && <Alert tone="negative">{error}</Alert>}
      {/* A full-page navigation: the backend redirects to Google. */}
      <a href={googleLoginUrl(next)} className={buttonClass("primary", "w-full")}>
        Continue with Google
      </a>
      <p className="text-[11px] leading-relaxed text-faint">
        We only ask for your name and email to sign you in. Drive access is requested separately,
        when you connect it.
      </p>
    </div>
  );
}

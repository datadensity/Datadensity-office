"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { GoogleConnectionCard } from "@/components/integrations/google-connection-card";
import { SpreadsheetCard } from "@/components/integrations/spreadsheet-card";
import { OrganizationForm } from "@/components/organization/organization-form";
import { useSession } from "@/components/session/session-provider";
import { ButtonLink } from "@/components/ui/button";
import { Loading } from "@/components/ui/loading";
import { cn } from "@/lib/cn";
import { getGoogleConnection, type GoogleConnection } from "@/lib/api/integrations";
import { createOrganization } from "@/lib/api/organizations";
import { browserTimeZone, guessCurrency } from "@/lib/locale";

const STEPS = ["Organisation", "Google Drive", "Spreadsheet"] as const;

export function OnboardingFlow() {
  const { user, organization, refresh } = useSession();
  const params = useSearchParams();
  const [driveConnected, setDriveConnected] = useState<boolean | null>(null);
  const onConnectionChange = useCallback(
    (c: GoogleConnection) => setDriveConnected(c.connected),
    [],
  );

  useEffect(() => {
    if (!organization) return;
    getGoogleConnection()
      .then(onConnectionChange)
      .catch(() => setDriveConnected(false));
  }, [organization, onConnectionChange]);

  const step = !organization ? 0 : driveConnected ? 2 : 1;

  const initial = useMemo(() => {
    const timezone = browserTimeZone();
    return { name: "", base_currency: guessCurrency(timezone), timezone };
  }, []);

  return (
    <div className="w-full max-w-xl border border-line bg-surface">
      <ol className="grid grid-cols-3 border-b border-line">
        {STEPS.map((label, i) => (
          <li
            key={label}
            className={cn(
              "flex items-center gap-3 border-b-2 px-6 py-4 text-[12px]",
              i === step ? "border-accent text-fg" : "border-transparent text-faint",
            )}
          >
            <span className={i < step ? "text-positive" : undefined}>
              {i < step ? "✓" : String(i + 1).padStart(2, "0")}
            </span>
            {label}
          </li>
        ))}
      </ol>

      <div className="flex flex-col gap-8 p-8">
        {step === 0 ? (
          <>
            <header className="flex flex-col gap-2">
              <h1 className="text-2xl">
                Welcome{user.name ? `, ${user.name.split(" ")[0]}` : ""}.
              </h1>
              <p className="text-[13px] leading-relaxed text-muted">
                Tell us about the business whose finances Datadensity office will look after.
              </p>
            </header>
            <OrganizationForm
              initial={initial}
              submitLabel="Create organisation"
              onSubmit={async (values) => {
                await createOrganization(values);
                await refresh();
              }}
            />
          </>
        ) : driveConnected === null ? (
          <Loading />
        ) : step === 1 ? (
          <>
            <header className="flex flex-col gap-2">
              <h1 className="text-2xl">Connect Google Drive.</h1>
              <p className="text-[13px] leading-relaxed text-muted">
                {organization?.name}&rsquo;s records will live in a Google Spreadsheet in your own
                Drive, so you always own and can see your data.
              </p>
            </header>
            <GoogleConnectionCard
              returnTo="/onboarding"
              errorCode={params.get("error")}
              onChange={onConnectionChange}
            />
            <div className="flex justify-end border-t border-line pt-6">
              <ButtonLink href="/dashboard" variant="ghost">
                Skip for now →
              </ButtonLink>
            </div>
          </>
        ) : (
          <>
            <header className="flex flex-col gap-2">
              <h1 className="text-2xl">Create your finance spreadsheet.</h1>
              <p className="text-[13px] leading-relaxed text-muted">
                One spreadsheet with a tab for each kind of record: customers, invoices, expenses
                and more. You can open and edit it in Google Sheets at any time.
              </p>
            </header>
            <SpreadsheetCard returnTo="/onboarding" />
            <div className="flex justify-end border-t border-line pt-6">
              <ButtonLink
                href="/dashboard"
                variant={organization?.spreadsheet_url ? "primary" : "ghost"}
              >
                {organization?.spreadsheet_url ? "Go to dashboard →" : "Skip for now →"}
              </ButtonLink>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

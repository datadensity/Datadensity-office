"use client";

import { useState } from "react";
import { BackgroundWorkPanel } from "@/components/maintenance/background-work-panel";
import { BackupsPanel } from "@/components/maintenance/backups-panel";
import { IntegrityPanel } from "@/components/maintenance/integrity-panel";
import { HrSettingsPanel } from "@/components/organization/hr-settings-panel";
import { ApprovalPolicyPanel } from "@/components/organization/approval-policy-panel";
import { InvoiceDetailsPanel } from "@/components/organization/invoice-details-panel";
import { MyChannelsPanel } from "@/components/organization/my-channels-panel";
import { OrganizationForm } from "@/components/organization/organization-form";
import { PermissionsPanel } from "@/components/organization/permissions-panel";
import { SessionsPanel } from "@/components/organization/sessions-panel";
import { TeamPanel } from "@/components/organization/team-panel";
import { useOrganization, useSession } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import { canManage, updateOrganization } from "@/lib/api/organizations";

export function SettingsView() {
  const { user, refresh, signOut } = useSession();
  const org = useOrganization();
  const editable = canManage(org.role);
  const [saved, setSaved] = useState(false);

  return (
    <div className="grid items-start gap-6 lg:grid-cols-3">
      <div className="flex flex-col gap-6 lg:col-span-2">
        <Panel title="Organisation">
          <div className="flex flex-col gap-6">
            {saved && <Alert tone="positive">Saved.</Alert>}
            {!editable && <Alert>Only owners and admins can change organisation details.</Alert>}
            <OrganizationForm
              // Remount after each save so the form compares against fresh values.
              key={org.version}
              initial={{ name: org.name, base_currency: org.base_currency, timezone: org.timezone }}
              submitLabel="Save changes"
              readOnly={!editable}
              requireChanges
              onSubmit={async (values) => {
                setSaved(false);
                try {
                  await updateOrganization(org.id, { ...values, version: org.version });
                } catch (err) {
                  if (err instanceof ApiError && err.status === 409) {
                    await refresh();
                    throw new Error(
                      "Someone else changed these details. The latest values are shown; apply your change again.",
                    );
                  }
                  throw err;
                }
                await refresh();
                setSaved(true);
              }}
            />
          </div>
        </Panel>
        <InvoiceDetailsPanel key={`invoice-${org.version}`} />
        {editable && org.spreadsheet_url && <HrSettingsPanel />}
        {editable && org.spreadsheet_url && (
          <>
            <BackupsPanel />
            <IntegrityPanel />
          </>
        )}
        {editable && <BackgroundWorkPanel />}
      </div>

      <div className="flex flex-col gap-6">
        <Panel title="Account">
          <div className="flex flex-col gap-4">
            <div className="flex flex-col gap-1">
              <span className="text-fg">{user.name ?? user.email}</span>
              <span className="text-[12px] text-muted">{user.email}</span>
            </div>
            <Button variant="secondary" onClick={() => void signOut()} className="w-full">
              Sign out
            </Button>
          </div>
        </Panel>

        <SessionsPanel />
        <MyChannelsPanel />
        <ApprovalPolicyPanel />
        <TeamPanel />
        <PermissionsPanel />
      </div>
    </div>
  );
}

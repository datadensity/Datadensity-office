"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useState } from "react";
import { AccountingPanel } from "@/components/integrations/accounting-panel";
import { ChannelsPanel } from "@/components/integrations/channels-panel";
import { CompanyMemoryPanel } from "@/components/integrations/company-memory-panel";
import { SyncLog } from "@/components/integrations/sync-log";
import { GoogleConnectionCard } from "@/components/integrations/google-connection-card";
import { SpreadsheetCard } from "@/components/integrations/spreadsheet-card";
import { useOrganization } from "@/components/session/session-provider";
import { Panel } from "@/components/ui/panel";
import { accountingApi, PROVIDER_LABEL } from "@/lib/api/accounting";
import { channelsApi } from "@/lib/api/channels";
import type { GoogleConnection } from "@/lib/api/integrations";
import { useResource } from "@/lib/use-resource";

/** `?error=` codes from the Xero connect redirect. */
const isAccountingError = (code: string) =>
  code.startsWith("xero_") || code === "accounting_tenant_in_use";

/** Errors from the Slack and Gmail redirects; the rest belong to the Drive card. */
const CHANNEL_ERRORS = new Set([
  "slack_denied",
  "slack_state",
  "slack_failed",
  "channel_account_in_use",
  "permission_denied",
  "conflict",
  "gmail_connected_by_other",
]);

export function IntegrationsView() {
  const params = useSearchParams();
  const org = useOrganization();
  const channels = useResource(() => channelsApi.overview(org.id), org.id);
  const error = params.get("error");
  const channelError = error && CHANNEL_ERRORS.has(error) ? error : null;
  const accountingError = error && isAccountingError(error) ? error : null;
  const accounting = useResource(() => accountingApi.overview(org.id), `accounting:${org.id}`);
  const [logKey, setLogKey] = useState(0);
  const connection = accounting.data?.connection;
  // Re-check the spreadsheet whenever the Drive connection changes.
  const [connected, setConnected] = useState<boolean | null>(null);
  const onConnectionChange = useCallback((c: GoogleConnection) => setConnected(c.connected), []);

  return (
    <div className="flex flex-col gap-6">
      <Panel title="Google account">
        <GoogleConnectionCard
          returnTo="/integrations"
          errorCode={channelError || accountingError ? null : error}
          onChange={onConnectionChange}
        />
      </Panel>

      <Panel title="Spreadsheet">
        {connected !== null && <SpreadsheetCard key={String(connected)} returnTo="/integrations" />}
      </Panel>

      <Panel title="Channels">
        <ChannelsPanel
          orgId={org.id}
          overview={channels}
          connected={params.get("connected")}
          errorCode={channelError}
        />
      </Panel>

      <Panel title="Company memory">
        <CompanyMemoryPanel
          orgId={org.id}
          connections={(channels.data?.connections ?? []).map((c) => c.channel).join()}
        />
      </Panel>

      <Panel title="Accounting software">
        <AccountingPanel
          orgId={org.id}
          overview={accounting}
          connected={params.get("connected")}
          errorCode={accountingError}
          onChange={() => setLogKey((k) => k + 1)}
        />
      </Panel>

      {connection && (
        <Panel title="Sync log">
          <SyncLog
            orgId={org.id}
            provider={PROVIDER_LABEL[connection.provider] ?? connection.provider}
            canRetry={Boolean(accounting.data?.can_manage)}
            refreshKey={logKey}
          />
        </Panel>
      )}
    </div>
  );
}

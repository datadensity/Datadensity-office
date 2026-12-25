"use client";

import { useState, type ReactNode } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClass } from "@/components/ui/button";
import {
  PROVIDER_LABEL,
  accountingApi,
  xeroConnectUrl,
  type AccountingOverview,
} from "@/lib/api/accounting";
import { formatDate, formatRelative } from "@/lib/locale";
import { oauthErrorMessage } from "@/lib/oauth-errors";
import type { Resource } from "@/lib/use-resource";
import { LedgerSettingsForm } from "./ledger-settings-form";

interface AccountingPanelProps {
  orgId: string;
  overview: Resource<AccountingOverview>;
  /** `?connected=` and `?error=` from the connect redirect. */
  connected?: string | null;
  errorCode?: string | null;
  /** After a sync is queued or settings change, so the log can refresh. */
  onChange?: () => void;
}

/** Xero now; QuickBooks and Tally listed for what comes later. */
export function AccountingPanel({
  orgId,
  overview,
  connected,
  errorCode,
  onChange,
}: AccountingPanelProps) {
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(
    connected === "xero" ? "Xero connected. Check the accounts below, then turn syncing on." : null,
  );
  const [pending, setPending] = useState(false);
  const data = overview.data;
  const redirectError = oauthErrorMessage(errorCode ?? null);

  async function act(write: () => Promise<unknown>, done: string) {
    setPending(true);
    setError(null);
    setNotice(null);
    try {
      await write();
      await overview.reload();
      setNotice(done);
      onChange?.();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  if (!data) return <ApiErrorAlert error={overview.error} />;
  const conn = data.connection;
  const name = PROVIDER_LABEL[data.provider] ?? data.provider;
  const manage = data.can_manage;

  let badge: ReactNode = <Badge>{data.available ? "Not connected" : "Not configured"}</Badge>;
  if (conn) {
    badge =
      conn.status === "ERROR" ? (
        <Badge tone="negative">Needs attention</Badge>
      ) : conn.settings.enabled ? (
        <Badge tone="positive">Syncing</Badge>
      ) : (
        <Badge tone="accent">Connected · syncing off</Badge>
      );
  }

  return (
    <div className="flex flex-col gap-5">
      {redirectError && <Alert tone="negative">{redirectError}</Alert>}
      {notice && <Alert tone="positive">{notice}</Alert>}
      <ApiErrorAlert error={error} />

      <ul className="divide-y divide-line border-y border-line">
        <li className="flex flex-col gap-5 py-4">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex min-w-0 flex-col gap-1.5">
              <div className="flex items-center gap-3">
                <span className="text-fg">{name}</span>
                {badge}
              </div>
              <span className="text-[12px] text-muted">
                {conn
                  ? [
                      conn.tenant_name,
                      conn.settings.post_as === "draft" ? "as drafts" : "as approved",
                      conn.settings.sync_from && `from ${formatDate(conn.settings.sync_from)}`,
                      conn.last_sync_at
                        ? `last sync ${formatRelative(conn.last_sync_at)}`
                        : "not synced yet",
                    ]
                      .filter(Boolean)
                      .join(" · ")
                  : data.available
                    ? `Approved invoices and expenses are sent to ${name}, with their customers and vendors. ${name} stays the books of record.`
                    : `The server has no ${name} app credentials yet. See docs/setup.md.`}
              </span>
              {conn?.last_error && (
                <span className="text-[12px] text-negative">{conn.last_error}</span>
              )}
            </div>
            {manage && data.available && (
              <div className="flex shrink-0 gap-2">
                {conn ? (
                  <>
                    {conn.status === "ERROR" && (
                      <a href={xeroConnectUrl(orgId)} className={buttonClass("primary")}>
                        Reconnect
                      </a>
                    )}
                    <Button
                      variant="secondary"
                      disabled={pending || !conn.settings.enabled || conn.status === "ERROR"}
                      onClick={() => void act(() => accountingApi.syncNow(orgId), "Syncing now.")}
                    >
                      Sync now
                    </Button>
                    <Button
                      variant="secondary"
                      disabled={pending}
                      onClick={() => {
                        if (
                          confirm(
                            `Disconnect ${name}? Nothing already sent is changed there; the sync log stays in your spreadsheet.`,
                          )
                        )
                          void act(() => accountingApi.disconnect(orgId), `${name} disconnected.`);
                      }}
                    >
                      Disconnect
                    </Button>
                  </>
                ) : (
                  <a href={xeroConnectUrl(orgId)} className={buttonClass("primary")}>
                    Connect {name}
                  </a>
                )}
              </div>
            )}
          </div>
          {conn && manage && (
            <LedgerSettingsForm
              key={conn.connected_at}
              orgId={orgId}
              provider={name}
              settings={conn.settings}
              onSaved={async () => {
                await overview.reload();
                setNotice("Settings saved.");
                onChange?.();
              }}
            />
          )}
        </li>
        <LaterRow
          name="QuickBooks Online"
          description="The same adapter interface; added when a customer needs it."
        />
        <LaterRow
          name="TallyPrime"
          description="Runs on your own computer, so it needs a small Datadensity office connector installed next to Tally."
        />
      </ul>

      {manage && data.available && (
        <details className="text-[12px]">
          <summary className="cursor-pointer select-none text-muted hover:text-fg">
            Address for the {name} app settings
          </summary>
          <dl className="mt-3 flex flex-col gap-1">
            <dt className="text-[10px] uppercase tracking-[0.16em] text-faint">
              {name} · Redirect URI
            </dt>
            <dd className="select-all break-all font-mono text-[12px] text-fg">
              {data.redirect_uri}
            </dd>
          </dl>
        </details>
      )}
    </div>
  );
}

function LaterRow({ name, description }: { name: string; description: string }) {
  return (
    <li className="flex items-center justify-between gap-4 py-4">
      <div className="flex flex-col gap-1.5">
        <span className="text-fg">{name}</span>
        <span className="text-[12px] text-muted">{description}</span>
      </div>
      <Badge>Later</Badge>
    </li>
  );
}

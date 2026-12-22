"use client";

import Link from "next/link";
import { useOrganization } from "@/components/session/session-provider";
import { Panel } from "@/components/ui/panel";
import { PROVIDER_LABEL, accountingApi } from "@/lib/api/accounting";
import { formatDateTime } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";
import { SyncBadge } from "./sync-badge";

/** On an invoice or expense page: whether it reached the accounting software.
 *  Shows nothing for records that were never sent. */
export function AccountingStatus({ entityId, version }: { entityId: string; version: number }) {
  const org = useOrganization();
  const rows = useResource(
    () => accountingApi.records(org.id, { entity_id: entityId }),
    `${org.id}:${entityId}:${version}`,
  );
  const row = rows.data?.[0];
  if (!row) return null;
  const provider = PROVIDER_LABEL[row.provider] ?? row.provider;

  return (
    <Panel title={provider} action={<SyncBadge status={row.sync_status} />}>
      <div className="flex flex-col gap-2 text-[13px]">
        {row.external_number && (
          <div className="flex justify-between gap-4">
            <span className="text-muted">Number there</span>
            <span className="text-fg">{row.external_number}</span>
          </div>
        )}
        {row.synced_at && (
          <div className="flex justify-between gap-4">
            <span className="text-muted">Sent</span>
            <span className="text-fg">{formatDateTime(row.synced_at)}</span>
          </div>
        )}
        {row.last_error && <p className="text-[12px] text-negative">{row.last_error}</p>}
        <Link
          href="/integrations"
          className="text-[12px] text-muted underline-offset-4 hover:text-accent hover:underline"
        >
          Sync log →
        </Link>
      </div>
    </Panel>
  );
}

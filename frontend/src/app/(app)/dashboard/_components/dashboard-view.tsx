"use client";

import { useOrganization } from "@/components/session/session-provider";
import { Panel } from "@/components/ui/panel";
import { financeApi } from "@/lib/api/finance";
import { useResource } from "@/lib/use-resource";
import { ActivityFeed } from "./activity-feed";
import { BankBalances } from "./bank-balances";
import { FinanceOverview } from "./finance-overview";
import { SetupChecklist } from "./setup-checklist";
import { WaitingList } from "./waiting-list";

export function DashboardView() {
  const org = useOrganization();
  // One request feeds the figures, the queues and the feed (the backend reads each tab once).
  const overview = useResource(() => financeApi.overview(org.id), `overview:${org.id}`);
  const data = overview.data;

  return (
    <>
      <FinanceOverview overview={overview} />

      <div className="grid gap-6 lg:grid-cols-3">
        <Panel title="Recent activity" className="lg:col-span-2">
          <ActivityFeed items={overview.error ? [] : (data?.activity ?? null)} />
        </Panel>

        <div className="flex flex-col gap-6">
          <BankBalances accounts={data?.accounts} />
          <Panel title="Waiting for you">
            <WaitingList attention={data?.attention ?? null} />
          </Panel>
          <SetupChecklist summary={data?.summary ?? null} />
        </div>
      </div>
    </>
  );
}

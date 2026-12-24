"use client";

import { useOrganization } from "@/components/session/session-provider";
import { bankingApi, type BankAccount } from "@/lib/api/banking";
import { useResource, type Resource } from "@/lib/use-resource";

/** Active bank and cash accounts, default first. An empty list means banking isn't set up. */
export function useAccounts(): Resource<BankAccount[]> {
  const org = useOrganization();
  return useResource(() => bankingApi.accounts(org.id), `accounts:${org.id}`);
}

/** The account a payment goes to when none is chosen. */
export function defaultAccountId(accounts: BankAccount[] | null, currency?: string): string {
  const usable = (accounts ?? []).filter((a) => !currency || a.currency === currency);
  return (usable.find((a) => a.is_default) ?? usable[0])?.id ?? "";
}

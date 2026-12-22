"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { CONTACT_NOUN } from "@/components/finance/contact-kind";
import { useOrganization } from "@/components/session/session-provider";
import { Badge } from "@/components/ui/badge";
import { ButtonLink } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/field";
import { Segmented } from "@/components/ui/segmented";
import { Table, Td, Th, Tr } from "@/components/ui/table";
import { financeApi, type Contact, type ContactKind } from "@/lib/api/finance";
import { useDebounced } from "@/lib/use-debounced";
import { useResource } from "@/lib/use-resource";

const TABS = [
  { value: "customers", label: "Customers" },
  { value: "vendors", label: "Vendors" },
] as const;

export function ContactsView() {
  const org = useOrganization();
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const kind: ContactKind = params.get("type") === "vendors" ? "vendors" : "customers";
  const [q, setQ] = useState("");
  const query = useDebounced(q.trim());
  const [archived, setArchived] = useState(false);

  const contacts = useResource(
    () => financeApi.listContacts<Contact>(org.id, kind, { q: query, include_archived: archived }),
    JSON.stringify([org.id, kind, query, archived]),
  );
  const noun = CONTACT_NOUN[kind];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <Segmented
          label="Contact type"
          options={TABS}
          value={kind}
          onChange={(v) => router.replace(`${pathname}?type=${v}`)}
        />
        <div className="flex flex-wrap items-center gap-3">
          <Input
            type="search"
            aria-label={`Search ${noun.many.toLowerCase()}`}
            placeholder="Search name, email, tax ID"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="w-64"
          />
          <label className="flex items-center gap-2 text-[12px] text-muted">
            <input
              type="checkbox"
              checked={archived}
              onChange={(e) => setArchived(e.target.checked)}
              className="accent-[var(--color-accent)]"
            />
            Show archived
          </label>
          <ButtonLink href={`/contacts/${kind}/new`}>New {noun.one.toLowerCase()}</ButtonLink>
        </div>
      </div>

      <ApiErrorAlert error={contacts.error} />

      {contacts.data && contacts.data.length === 0 ? (
        <EmptyState
          title={q ? "Nothing matches" : `No ${noun.many.toLowerCase()} yet`}
          description={
            kind === "customers"
              ? "Customers are the businesses you invoice. Add one to start invoicing."
              : "Vendors are the businesses you pay. Add one to record their bills."
          }
          action={
            !q && (
              <ButtonLink href={`/contacts/${kind}/new`} variant="secondary">
                Add {noun.one.toLowerCase()}
              </ButtonLink>
            )
          }
        />
      ) : (
        <Table>
          <thead>
            <tr>
              <Th>Name</Th>
              <Th>Email</Th>
              <Th>Tax ID</Th>
              <Th>Currency</Th>
              <Th align="right">Terms</Th>
            </tr>
          </thead>
          <tbody>
            {contacts.data?.map((c) => (
              <Tr key={c.id}>
                <Td>
                  <Link
                    href={`/contacts/${kind}/${c.id}`}
                    className="text-fg underline-offset-4 hover:text-accent hover:underline"
                  >
                    {c.name}
                  </Link>
                  {c.status === "ARCHIVED" && (
                    <span className="ml-3">
                      <Badge>Archived</Badge>
                    </span>
                  )}
                </Td>
                <Td className="text-muted">{c.email ?? "—"}</Td>
                <Td className="text-muted">{c.tax_id ?? "—"}</Td>
                <Td className="text-muted">{c.currency ?? org.base_currency}</Td>
                <Td align="right" className="text-muted">
                  {c.payment_terms_days != null ? `${c.payment_terms_days} days` : "—"}
                </Td>
              </Tr>
            ))}
            {!contacts.data && !contacts.error && (
              <Tr>
                <Td colSpan={5} className="text-muted">
                  Loading…
                </Td>
              </Tr>
            )}
          </tbody>
        </Table>
      )}
    </div>
  );
}

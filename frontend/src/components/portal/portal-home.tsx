"use client";

import { useState } from "react";
import { ClaimStatusBadge } from "@/components/hr/claim-status";
import { Alert } from "@/components/ui/alert";
import { Button, ButtonLink, buttonClass } from "@/components/ui/button";
import { Loading } from "@/components/ui/loading";
import { Panel } from "@/components/ui/panel";
import type { Claim } from "@/lib/api/hr";
import { portalApi, type PortalMe } from "@/lib/api/portal";
import { formatDate } from "@/lib/locale";
import { formatMoney } from "@/lib/money";
import { useResource } from "@/lib/use-resource";
import { PortalProblem } from "./portal-problem";

/** What a signed-in employee sees: their details, documents, payslips and claims. */
export function PortalHome({ me }: { me: PortalMe }) {
  const claims = useResource(() => portalApi.claims(), "portal:claims");
  const payslips = useResource(() => portalApi.payslips(), "portal:payslips");

  return (
    <div className="flex flex-col gap-8">
      {me.has_left ? (
        <Alert>
          Your last working day was {me.last_working_day && formatDate(me.last_working_day)}.
          You can still download your documents and follow your claims here
          {me.portal_until && ` until ${formatDate(me.portal_until)}`}. New claims can’t be made.
        </Alert>
      ) : (
        me.last_working_day && (
          <Alert>Your last working day is {formatDate(me.last_working_day)}.</Alert>
        )
      )}
      <section className="grid gap-px border border-line bg-line md:grid-cols-[1fr_auto]">
        <div className="flex flex-col gap-5 bg-surface p-6">
          <div className="flex flex-col gap-1">
            <h1 className="text-2xl text-fg">{me.name}</h1>
            <p className="text-[13px] text-muted">
              {me.designation}
              {me.department && ` · ${me.department}`}
            </p>
          </div>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-4 text-[13px]">
            <Item label="Employee code" value={me.employee_code} mono />
            <Item label="Joined" value={me.joining_date ? formatDate(me.joining_date) : "—"} />
            <Item label="Email" value={me.email ?? "—"} />
            <Item label="Phone" value={me.phone ?? "—"} />
            <Item
              label="Monthly gross salary"
              value={me.monthly_gross ? formatMoney(me.monthly_gross, me.currency) : "—"}
              mono
            />
            <Item
              label="Claims paid to"
              value={me.bank_account_last4 ? `Account ending ${me.bank_account_last4}` : "—"}
            />
          </dl>
          <div className="flex flex-wrap gap-2 pt-1">
            <a className={buttonClass("secondary")} href={portalApi.idCardUrl(true)}>
              Download ID card
            </a>
            <a
              className={buttonClass("secondary")}
              href={portalApi.joiningLetterUrl()}
              target="_blank"
              rel="noreferrer"
            >
              Joining letter
            </a>
            {me.has_relieving_letter && (
              <a className={buttonClass("secondary")} href={portalApi.relievingLetterUrl()}>
                Relieving letter
              </a>
            )}
            <ButtonLink variant="ghost" href="/portal/pin">
              Change PIN
            </ButtonLink>
          </div>
        </div>
        <div className="flex items-center justify-center bg-surface p-6">
          {/* eslint-disable-next-line @next/next/no-img-element -- private, cookie-authenticated image */}
          <img
            src={portalApi.idCardUrl()}
            alt={`ID card of ${me.name}`}
            className="w-56 border border-line"
          />
        </div>
      </section>

      <Panel title="Payslips">
        {payslips.error ? (
          <PortalProblem error={payslips.error} />
        ) : !payslips.data ? (
          <Loading />
        ) : payslips.data.length === 0 ? (
          <p className="text-[13px] text-muted">
            No payslips yet. Each month&rsquo;s payslip appears here once salaries are paid.
          </p>
        ) : (
          <ul className="-my-5 divide-y divide-line">
            {payslips.data.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center justify-between gap-3 py-4">
                <div className="flex flex-col gap-1">
                  <span className="text-[13px] text-fg">{p.month_label}</span>
                  <span className="text-[12px] text-faint">
                    Gross {formatMoney(p.gross, me.currency)} ·{" "}
                    {p.tds_status === "HELD"
                      ? `TDS ${formatMoney(p.tds, me.currency)}`
                      : "No TDS deducted"}
                  </span>
                </div>
                <div className="flex items-center gap-4">
                  <span className="font-mono text-[13px] text-fg">
                    {formatMoney(p.net, me.currency)}
                  </span>
                  <a
                    href={portalApi.payslipUrl(p.id)}
                    className="text-[12px] text-accent hover:underline"
                  >
                    Download
                  </a>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel
        title="Expense claims"
        action={
          !me.has_left && (
            <ButtonLink href="/portal/claims/new" className="h-7 px-3 text-[12px]">
              New claim
            </ButtonLink>
          )
        }
      >
        {claims.error ? (
          <PortalProblem error={claims.error} />
        ) : !claims.data ? (
          <Loading />
        ) : claims.data.length === 0 ? (
          <p className="text-[13px] leading-relaxed text-muted">
            {me.has_left
              ? "No claims."
              : "No claims yet. Spent your own money on work, like travel, a client meal or supplies? Add a claim with the receipt and it goes to HR for approval."}
          </p>
        ) : (
          <ul className="-my-5 divide-y divide-line">
            {claims.data.map((claim) => (
              <ClaimRow
                key={claim.id}
                claim={claim}
                canWithdraw={!me.has_left}
                onChange={(next) =>
                  claims.set(claims.data!.map((c) => (c.id === next.id ? next : c)))
                }
              />
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}

function Item({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <dt className="text-[11px] uppercase tracking-[0.16em] text-faint">{label}</dt>
      <dd className={mono ? "font-mono text-fg" : "truncate text-fg"}>{value}</dd>
    </div>
  );
}

function ClaimRow({
  claim,
  canWithdraw,
  onChange,
}: {
  claim: Claim;
  canWithdraw: boolean;
  onChange: (c: Claim) => void;
}) {
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  async function withdraw() {
    if (!window.confirm(`Withdraw claim ${claim.claim_number}? HR will no longer see it.`)) return;
    setPending(true);
    setError(null);
    try {
      onChange(await portalApi.withdraw(claim.id, claim.version));
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <li className="flex flex-col gap-3 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex items-center gap-3">
            <span className="font-mono text-[12px] text-faint">{claim.claim_number}</span>
            <ClaimStatusBadge status={claim.status} />
          </div>
          <p className="text-[14px] text-fg">{claim.description}</p>
          <p className="text-[12px] text-muted">
            {claim.category} · spent {formatDate(claim.expense_date)}
          </p>
        </div>
        <span className="font-mono text-[15px] text-fg">
          {formatMoney(claim.amount, claim.currency)}
        </span>
      </div>
      {claim.status === "REJECTED" && claim.decision_note && (
        <Alert tone="negative">Not approved: {claim.decision_note}</Alert>
      )}
      {claim.status === "APPROVED" && (
        <p className="text-[12px] text-muted">
          Approved{claim.decided_at && ` on ${formatDate(claim.decided_at)}`}. Payment is on its way.
          {claim.decision_note && ` Note: ${claim.decision_note}`}
        </p>
      )}
      {claim.status === "PAID" && (
        <p className="text-[12px] text-muted">
          Paid{claim.paid_at && ` on ${formatDate(claim.paid_at)}`}
          {claim.payment_reference && ` · reference ${claim.payment_reference}`}
        </p>
      )}
      <PortalProblem error={error} />
      <div className="flex flex-wrap gap-4 text-[12px]">
        {claim.has_receipt && (
          <a
            href={portalApi.receiptUrl(claim.id)}
            target="_blank"
            rel="noreferrer"
            className="text-muted underline-offset-4 hover:text-fg hover:underline"
          >
            View receipt
          </a>
        )}
        {claim.status === "SUBMITTED" && canWithdraw && (
          <Button
            variant="ghost"
            className="h-auto px-0 text-[12px]"
            onClick={() => void withdraw()}
            disabled={pending}
          >
            {pending ? "Withdrawing…" : "Withdraw"}
          </Button>
        )}
      </div>
    </li>
  );
}


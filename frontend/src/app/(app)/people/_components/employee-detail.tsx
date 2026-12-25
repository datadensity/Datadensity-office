"use client";

import { notFound } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { EmployeeStatus } from "@/components/hr/employee-status";
import { ExitPanel, portalLastDay } from "@/components/hr/exit-panel";
import { OpeningPanel } from "@/components/hr/opening-panel";
import { LinkCard } from "@/components/hr/link-card";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Button, ButtonLink, buttonClass } from "@/components/ui/button";
import { Loading } from "@/components/ui/loading";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import {
  FILE_LABEL,
  GENDERS,
  hrApi,
  type Employee,
  type FileKind,
  type OnboardingLink,
} from "@/lib/api/hr";
import { formatDate, formatDateTime } from "@/lib/locale";
import { formatMoney } from "@/lib/money";
import { useResource } from "@/lib/use-resource";

export function EmployeeDetail({ id }: { id: string }) {
  const org = useOrganization();
  const employee = useResource(() => hrApi.employee(org.id, id), `${org.id}:${id}`);
  const [link, setLink] = useState<OnboardingLink | null>(null);
  const [resetLink, setResetLink] = useState<OnboardingLink | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const sending =
    employee.data?.welcome_status === "PENDING" || employee.data?.relieving_status === "PENDING";
  const reload = employee.reload;

  // The welcome email goes out in the background: look again until it settles.
  useEffect(() => {
    if (!sending) return;
    const timer = setInterval(() => void reload(), 5000);
    return () => clearInterval(timer);
  }, [sending, reload]);

  if (employee.error instanceof ApiError && employee.error.status === 404) notFound();
  if (!employee.data) {
    return employee.error ? <ApiErrorAlert error={employee.error} /> : <Loading />;
  }
  const e = employee.data;
  const active = e.status === "ACTIVE";
  const onboarded = e.status !== "INVITED"; // active, leaving or left

  async function run(write: () => Promise<unknown>) {
    setPending(true);
    setError(null);
    try {
      await write();
      await employee.reload();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/people">People</BackLink>
      <PageHeader
        eyebrow={e.employee_code}
        title={e.name}
        description={[e.designation, e.department].filter(Boolean).join(" · ")}
        actions={
          <ButtonLink href={`/people/${e.id}/edit`} variant="secondary">
            Edit
          </ButtonLink>
        }
      />

      <ApiErrorAlert error={error} />
      {link && <LinkCard link={link} name={e.name.split(" ")[0]} />}
      {resetLink && (
        <LinkCard link={resetLink} name={e.name.split(" ")[0]} title="PIN reset link" />
      )}

      <div className="grid items-start gap-6 lg:grid-cols-3">
        <div className="flex flex-col gap-6 lg:col-span-2">
          {onboarded ? (
            <Details employee={e} currency={org.base_currency} />
          ) : (
            <Panel title="Onboarding">
              <div className="flex flex-col gap-5">
                {e.link_expires_at && !link ? (
                  <p className="text-[13px] leading-relaxed text-muted">
                    Waiting for {e.name.split(" ")[0]} to fill in the form. The link works until{" "}
                    <span className="text-fg">{formatDateTime(e.link_expires_at)}</span>. Lost it?
                    A new link replaces the old one.
                  </p>
                ) : (
                  !link && (
                    <p className="text-[13px] leading-relaxed text-muted">
                      {e.email
                        ? "The onboarding link has expired. Make a new one: it is emailed to them again."
                        : "The onboarding link has expired. Make a new one and send it again."}
                    </p>
                  )
                )}
                <div>
                  <Button
                    variant={e.link_expired ? "primary" : "secondary"}
                    disabled={pending}
                    onClick={() =>
                      void run(async () => setLink(await hrApi.newLink(org.id, e.id)))
                    }
                  >
                    {e.email ? "Email a new link" : "New link"}
                  </Button>
                </div>
              </div>
            </Panel>
          )}
          {e.files.length > 0 && <Documents employee={e} />}
          {e.notes && (
            <Panel title="Notes">
              <p className="whitespace-pre-line text-[13px] leading-relaxed text-muted">{e.notes}</p>
            </Panel>
          )}
        </div>

        <div className="flex flex-col gap-6">
          <Panel title="Status" action={<EmployeeStatus employee={e} />}>
            <dl className="flex flex-col gap-3 text-[13px]">
              <Row label="Added">{formatDate(e.created_at)}</Row>
              <Row label="Joined">{e.joining_date && formatDate(e.joining_date)}</Row>
              <Row label="Onboarded">{e.onboarded_at && formatDateTime(e.onboarded_at)}</Row>
              <Row label="Policies">
                {e.policies_accepted_at &&
                  `Accepted ${formatDateTime(e.policies_accepted_at)} · v${e.policies_version}`}
              </Row>
              {e.status === "EXITED" && (
                <Row label="Left">{e.last_working_day && formatDate(e.last_working_day)}</Row>
              )}
            </dl>
          </Panel>

          {onboarded && <ExitPanel employee={e} onChanged={employee.set} />}

          {onboarded && e.status !== "EXITED" && (
            <OpeningPanel
              key={e.version}
              employee={e}
              currency={org.base_currency}
              onChanged={() => void employee.reload()}
            />
          )}

          {onboarded && (
            <Panel title="E-ID card">
              <div className="flex flex-col gap-4">
                {/* eslint-disable-next-line @next/next/no-img-element -- drawn by our API, sent with the session cookie */}
                <img
                  src={`${hrApi.idCardUrl(org.id, e.id)}${e.version ? `?v=${e.version}` : ""}`}
                  alt={`E-ID card of ${e.name}`}
                  className="w-full border border-line"
                />
                <div className="grid grid-cols-2 gap-3">
                  <a href={hrApi.idCardUrl(org.id, e.id, true)} className={buttonClass("secondary")}>
                    E-ID card
                  </a>
                  <a href={hrApi.joiningLetterUrl(org.id, e.id)} className={buttonClass("secondary")}>
                    Joining letter
                  </a>
                </div>
                <p className="text-[12px] text-faint">
                  Drawn from the current details, so a correction shows here at once.
                </p>
              </div>
            </Panel>
          )}

          {onboarded && (
            <Panel title="Employee portal">
              <div className="flex flex-col gap-4 text-[13px]">
                {e.portal_locked_until ? (
                  <Alert tone="negative">
                    Locked after too many wrong PINs, until{" "}
                    {formatDateTime(e.portal_locked_until)}. A PIN reset link unlocks it.
                  </Alert>
                ) : (
                  <p className="text-muted">
                    {!e.portal_ready
                      ? "No PIN yet."
                      : e.status === "EXITED"
                        ? `Can sign in with ${e.employee_code}, read-only, until ${formatDate(portalLastDay(e.last_working_day!))}: documents and claims, no new claims.`
                        : `Signs in with ${e.employee_code} and their PIN to claim expenses and download their documents.`}
                  </p>
                )}
                <div>
                  <Button
                    variant="secondary"
                    disabled={pending}
                    onClick={() =>
                      void run(async () => setResetLink(await hrApi.pinResetLink(org.id, e.id)))
                    }
                  >
                    PIN reset link
                  </Button>
                </div>
                <p className="text-[12px] text-faint">
                  For a forgotten PIN. The link works once, for 24 hours; the old PIN stops working
                  when a new one is set.
                </p>
              </div>
            </Panel>
          )}

          {active && (
            <Panel title="Welcome email">
              <div className="flex flex-col gap-4 text-[13px]">
                {e.welcome_status === "SENT" && (
                  <p className="text-muted">
                    Sent to <span className="text-fg">{e.email}</span>
                    {e.welcome_sent_at && ` on ${formatDateTime(e.welcome_sent_at)}`}, with the
                    joining letter and E-ID card attached.
                  </p>
                )}
                {sending && <p className="text-muted">Sending to {e.email}…</p>}
                {e.welcome_status === "FAILED" && (
                  <Alert tone="negative">{e.welcome_error ?? "The email could not be sent."}</Alert>
                )}
                {!sending && (
                  <div>
                    <Button
                      variant={e.welcome_status === "FAILED" ? "primary" : "secondary"}
                      disabled={pending}
                      onClick={() => void run(() => hrApi.resendWelcome(org.id, e.id))}
                    >
                      Resend
                    </Button>
                  </div>
                )}
              </div>
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}

function Details({ employee: e, currency }: { employee: Employee; currency: string }) {
  const gender = GENDERS.find((g) => g.value === e.gender)?.label;
  return (
    <Panel title="Details">
      <div className="grid gap-8 md:grid-cols-2">
        <Group title="Personal">
          <Row label="Date of birth">{e.date_of_birth && formatDate(e.date_of_birth)}</Row>
          <Row label="Gender">{gender}</Row>
          <Row label="Blood group">{e.blood_group}</Row>
          <Row label="Father / spouse">{e.father_or_spouse_name}</Row>
        </Group>
        <Group title="Contact">
          <Row label="Email">{e.email}</Row>
          <Row label="Mobile">{e.phone}</Row>
          <Row label="Address">{e.current_address}</Row>
          <Row label="Permanent">{e.permanent_address ?? (e.current_address && "Same as current")}</Row>
        </Group>
        <Group title="Emergency contact">
          <Row label="Name">
            {e.emergency_contact_name}
            {e.emergency_contact_relation && (
              <span className="text-faint"> ({e.emergency_contact_relation})</span>
            )}
          </Row>
          <Row label="Mobile">{e.emergency_contact_phone}</Row>
        </Group>
        <Group title="Salary">
          <Row label="Monthly gross">
            {e.monthly_gross ? formatMoney(e.monthly_gross, currency) : "Not set: add it in Edit"}
          </Row>
          <Row label="Yearly">
            {e.monthly_gross && formatMoney((Number(e.monthly_gross) * 12).toFixed(2), currency)}
          </Row>
        </Group>
        <Group title="Identity and bank">
          <Row label="PAN">{e.pan}</Row>
          <Row label="Aadhaar">{e.aadhaar_last4 && `XXXX XXXX ${e.aadhaar_last4}`}</Row>
          <Row label="Account">
            {e.bank_account_number &&
              [e.bank_account_name, e.bank_account_number].filter(Boolean).join(" · ")}
          </Row>
          <Row label="IFSC">{e.bank_ifsc}</Row>
        </Group>
      </div>
    </Panel>
  );
}

function Documents({ employee: e }: { employee: Employee }) {
  const org = useOrganization();
  return (
    <Panel title="Documents">
      <div className="grid gap-px border border-line bg-line sm:grid-cols-2">
        {e.files.map((kind: FileKind) => {
          const url = hrApi.fileUrl(org.id, e.id, kind);
          return (
            <div key={kind} className="flex flex-col bg-surface">
              <div className="flex h-10 items-center justify-between border-b border-line px-4">
                <span className="text-[11px] uppercase tracking-[0.16em] text-muted">
                  {FILE_LABEL[kind]}
                </span>
                <a
                  href={url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-[12px] text-accent hover:underline"
                >
                  Open
                </a>
              </div>
              {/* An iframe shows both images and PDFs (Aadhaar and PAN may be either). */}
              <iframe src={url} title={FILE_LABEL[kind]} className="h-56 w-full bg-ink" />
            </div>
          );
        })}
      </div>
      <p className="mt-4 text-[12px] text-faint">
        Kept in your Drive under HR / {e.employee_code}. Share that folder with care: these are
        identity documents.
      </p>
    </Panel>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-3">
      <h3 className="text-[11px] uppercase tracking-[0.18em] text-accent">{title}</h3>
      <dl className="flex flex-col gap-3 text-[13px]">{children}</dl>
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[7rem_1fr] gap-3">
      <dt className="text-faint">{label}</dt>
      <dd className="whitespace-pre-line break-words text-fg">{children || "—"}</dd>
    </div>
  );
}

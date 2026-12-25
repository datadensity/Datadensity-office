"use client";

import Link from "next/link";
import { useState, type FormEvent, type ReactNode } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { Button, buttonClass } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { Panel } from "@/components/ui/panel";
import {
  EXIT_REASONS,
  hrApi,
  hrFieldErrors,
  reimbursementsApi,
  type Employee,
  type ExitReason,
} from "@/lib/api/hr";
import { formatDate, formatDateTime } from "@/lib/locale";
import { todayIso } from "@/lib/money";
import { useResource } from "@/lib/use-resource";

/** The last day an employee who left can sign in (backend app/hr/exits.py). */
export function portalLastDay(lastWorkingDay: string): string {
  const d = new Date(`${lastWorkingDay}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + 90);
  return d.toISOString().slice(0, 10);
}

const REASON_LABEL = Object.fromEntries(EXIT_REASONS.map((r) => [r.value, r.label])) as Record<
  ExitReason,
  string
>;

/**
 * Offboarding (D-050). Record the last working day; on that day at 6 pm the
 * employee is marked as left and the relieving letter is emailed. Until then
 * the exit can be changed or cancelled.
 */
export function ExitPanel({
  employee: e,
  onChanged,
}: {
  employee: Employee;
  onChanged: (employee: Employee) => void;
}) {
  const org = useOrganization();
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const first = e.name.split(" ")[0];
  const leaving = e.status === "ACTIVE" && e.last_working_day !== null;

  async function run(write: () => Promise<Employee>) {
    setPending(true);
    setError(null);
    try {
      onChanged(await write());
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  if (editing) {
    return (
      <Panel title={leaving ? "Change the exit" : "Offboard"}>
        <ExitForm
          employee={e}
          onDone={(saved) => {
            setEditing(false);
            onChanged(saved);
          }}
          onCancel={() => setEditing(false)}
        />
      </Panel>
    );
  }

  if (e.status === "EXITED") {
    return (
      <Panel title="Exit">
        <div className="flex flex-col gap-4 text-[13px]">
          <ExitFacts employee={e} />
          {e.relieving_status === "SENT" && (
            <p className="text-muted">
              Relieving letter sent to <span className="text-fg">{e.email}</span>
              {e.relieving_sent_at && ` on ${formatDateTime(e.relieving_sent_at)}`}.
            </p>
          )}
          {e.relieving_status === "PENDING" && <p className="text-muted">Sending the letter…</p>}
          {e.relieving_status === "FAILED" && (
            <Alert tone="negative">
              {e.relieving_error ?? "The relieving letter could not be sent."}
            </Alert>
          )}
          {e.last_working_day && (
            <p className="text-muted">
              Their portal is read-only until {formatDate(portalLastDay(e.last_working_day))}:
              documents and claims to follow, no new claims.
            </p>
          )}
          <ApiErrorAlert error={error} />
          <div className="flex flex-wrap gap-3">
            <a href={hrApi.relievingLetterUrl(org.id, e.id)} className={buttonClass("secondary")}>
              Relieving letter
            </a>
            <Button
              variant={e.relieving_status === "FAILED" ? "primary" : "ghost"}
              disabled={pending || e.relieving_status === "PENDING"}
              onClick={() => void run(() => hrApi.resendRelieving(org.id, e.id))}
            >
              Resend
            </Button>
          </div>
        </div>
      </Panel>
    );
  }

  if (leaving) {
    return (
      <Panel title="Exit">
        <div className="flex flex-col gap-4 text-[13px]">
          <Alert>
            {first} is leaving. Their last working day is{" "}
            <span className="text-fg">{formatDate(e.last_working_day!)}</span>. That evening at 6
            pm they are marked as left and the relieving letter goes to {e.email ?? "their email"}.
          </Alert>
          <ExitFacts employee={e} />
          <OpenClaims employeeId={e.id} />
          <ApiErrorAlert error={error} />
          <div className="flex flex-wrap gap-3">
            <Button variant="secondary" onClick={() => setEditing(true)} disabled={pending}>
              Change
            </Button>
            <a href={hrApi.relievingLetterUrl(org.id, e.id)} className={buttonClass("ghost")}>
              Preview letter
            </a>
            <Button
              variant="danger"
              disabled={pending}
              onClick={() => {
                if (window.confirm(`Cancel ${first}'s exit? They stay on as an active employee.`))
                  void run(() => hrApi.cancelExit(org.id, e.id, e.version));
              }}
            >
              Cancel exit
            </Button>
          </div>
        </div>
      </Panel>
    );
  }

  return (
    <Panel title="Offboarding">
      <div className="flex flex-col gap-4 text-[13px]">
        <p className="leading-relaxed text-muted">
          When {first} leaves, record their last working day. That evening they are marked as left,
          and a relieving letter is filed in Drive and emailed to them. Their portal stays open,
          read-only, for 90 days.
        </p>
        <div>
          <Button variant="secondary" onClick={() => setEditing(true)}>
            Offboard…
          </Button>
        </div>
      </div>
    </Panel>
  );
}

function ExitFacts({ employee: e }: { employee: Employee }) {
  return (
    <dl className="flex flex-col gap-2">
      <Fact label="Reason">{e.exit_reason && REASON_LABEL[e.exit_reason]}</Fact>
      {e.resignation_date && <Fact label="Resigned on">{formatDate(e.resignation_date)}</Fact>}
      <Fact label="Last day">{e.last_working_day && formatDate(e.last_working_day)}</Fact>
      {e.exit_note && <Fact label="Note">{e.exit_note}</Fact>}
    </dl>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[6.5rem_1fr] gap-3">
      <dt className="text-faint">{label}</dt>
      <dd className="whitespace-pre-line break-words text-fg">{children || "—"}</dd>
    </div>
  );
}

/** Claims still to decide or pay: settle them before the employee goes. */
function OpenClaims({ employeeId }: { employeeId: string }) {
  const org = useOrganization();
  const claims = useResource(() => reimbursementsApi.list(org.id), `claims:${org.id}:all`);
  const mine = (claims.data ?? []).filter((c) => c.employee_id === employeeId);
  const waiting = mine.filter((c) => c.status === "SUBMITTED").length;
  const unpaid = mine.filter((c) => c.status === "APPROVED").length;
  if (waiting + unpaid === 0) return null;
  const parts = [
    waiting && `${waiting} claim${waiting > 1 ? "s" : ""} waiting for a decision`,
    unpaid && `${unpaid} approved but not paid`,
  ].filter(Boolean);
  return (
    <Alert tone="negative">
      Open reimbursements: {parts.join(", ")}.{" "}
      <Link href="/reimbursements" className="text-accent hover:underline">
        Settle them
      </Link>{" "}
      before the last day.
    </Alert>
  );
}

function ExitForm({
  employee: e,
  onDone,
  onCancel,
}: {
  employee: Employee;
  onDone: (employee: Employee) => void;
  onCancel: () => void;
}) {
  const org = useOrganization();
  const [reason, setReason] = useState<ExitReason>(e.exit_reason ?? "RESIGNED");
  const [lastDay, setLastDay] = useState(e.last_working_day ?? "");
  const [resigned, setResigned] = useState(e.resignation_date ?? "");
  const [note, setNote] = useState(e.exit_note ?? "");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const errors = hrFieldErrors(error);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      onDone(
        await hrApi.recordExit(org.id, e.id, {
          version: e.version,
          reason,
          last_working_day: lastDay,
          resignation_date: reason === "RESIGNED" && resigned ? resigned : undefined,
          note: note.trim() || undefined,
        }),
      );
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  const past = lastDay !== "" && lastDay < todayIso();

  return (
    <form onSubmit={submit} className="flex flex-col gap-5" noValidate>
      <ApiErrorAlert error={error} />
      <Field label="Reason" htmlFor="x-reason" error={errors.reason}>
        <Select
          id="x-reason"
          value={reason}
          onChange={(ev) => setReason(ev.target.value as ExitReason)}
        >
          {EXIT_REASONS.map((r) => (
            <option key={r.value} value={r.value}>
              {r.label}
            </option>
          ))}
        </Select>
      </Field>
      {reason === "RESIGNED" && (
        <Field
          label="Resigned on"
          htmlFor="x-resigned"
          hint="Optional. Quoted in the relieving letter."
          error={errors.resignation_date}
        >
          <Input
            id="x-resigned"
            type="date"
            value={resigned}
            max={todayIso()}
            onChange={(ev) => setResigned(ev.target.value)}
          />
        </Field>
      )}
      <Field
        label="Last working day"
        htmlFor="x-last"
        hint={
          past
            ? "In the past: they are marked as left, and the letter sent, within a minute."
            : "They are marked as left that evening at 6 pm."
        }
        error={errors.last_working_day}
      >
        <Input
          id="x-last"
          type="date"
          value={lastDay}
          min={e.joining_date ?? undefined}
          onChange={(ev) => setLastDay(ev.target.value)}
          required
        />
      </Field>
      <Field
        label="Note"
        htmlFor="x-note"
        hint="Only owners and admins see this. Not printed in the letter."
        error={errors.note}
      >
        <Textarea
          id="x-note"
          rows={2}
          maxLength={2000}
          value={note}
          onChange={(ev) => setNote(ev.target.value)}
        />
      </Field>
      <div className="flex gap-3">
        <Button type="submit" disabled={pending || !lastDay}>
          {pending ? "Saving…" : "Record exit"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Back
        </Button>
      </div>
    </form>
  );
}

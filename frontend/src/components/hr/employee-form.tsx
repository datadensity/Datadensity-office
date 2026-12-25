"use client";

import { useState, type FormEvent, type ReactNode } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { ApiError } from "@/lib/api/client";
import { formatMoney } from "@/lib/money";
import {
  BLOOD_GROUPS,
  GENDERS,
  hrApi,
  hrFieldErrors,
  type Employee,
  type EmployeeUpdateInput,
  type Gender,
} from "@/lib/api/hr";

const TEXT_KEYS = [
  "name",
  "designation",
  "department",
  "joining_date",
  "monthly_gross",
  "email",
  "phone",
  "date_of_birth",
  "gender",
  "blood_group",
  "father_or_spouse_name",
  "current_address",
  "permanent_address",
  "emergency_contact_name",
  "emergency_contact_relation",
  "emergency_contact_phone",
  "pan",
  "bank_account_name",
  "bank_account_number",
  "bank_ifsc",
  "notes",
] as const;

type Key = (typeof TEXT_KEYS)[number];
type Values = Record<Key, string>;

interface EmployeeFormProps {
  employee: Employee;
  onSaved: (employee: Employee) => void;
  onCancel: () => void;
}

/**
 * Everything an owner or admin may correct. The whole record is sent (PUT):
 * an emptied field is cleared. The Aadhaar number can't be edited; only its
 * last four digits are kept.
 */
export function EmployeeForm({ employee, onSaved, onCancel }: EmployeeFormProps) {
  const org = useOrganization();
  const [values, setValues] = useState<Values>(
    () => Object.fromEntries(TEXT_KEYS.map((k) => [k, employee[k] ?? ""])) as Values,
  );
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const errors = hrFieldErrors(error);

  const set = (key: Key) => (e: { target: { value: string } }) =>
    setValues((v) => ({ ...v, [key]: e.target.value }));

  const text = (key: Key, label: string, props: Partial<Parameters<typeof Input>[0]> = {}) => (
    <Field label={label} htmlFor={`e-${key}`} error={errors[key]}>
      <Input id={`e-${key}`} value={values[key]} onChange={set(key)} maxLength={200} {...props} />
    </Field>
  );

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    const optional = (v: string) => v.trim() || undefined;
    const input: EmployeeUpdateInput = {
      ...(Object.fromEntries(TEXT_KEYS.map((k) => [k, values[k].trim()])) as Values),
      // Not text: an empty value must be left out, not sent as "".
      joining_date: optional(values.joining_date),
      monthly_gross: optional(values.monthly_gross),
      date_of_birth: optional(values.date_of_birth),
      gender: (optional(values.gender) as Gender | undefined) ?? undefined,
      version: employee.version,
    };
    try {
      onSaved(await hrApi.update(org.id, employee.id, input));
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  const conflict = error instanceof ApiError && error.status === 409;

  return (
    <form onSubmit={submit} className="flex flex-col gap-10" noValidate>
      {conflict ? (
        <ApiErrorAlert
          error={new Error("Someone else changed this employee. Go back and open it again.")}
        />
      ) : (
        <ApiErrorAlert error={error} />
      )}

      <Section title="Role">
        {text("name", "Full name", { required: true, autoFocus: true })}
        {text("designation", "Role", { maxLength: 100, required: true })}
        {text("department", "Department", { maxLength: 100 })}
        {text("joining_date", "Joining date", { type: "date" })}
      </Section>

      <Section title="Salary">
        <SalaryField
          value={values.monthly_gross}
          onChange={set("monthly_gross")}
          error={errors.monthly_gross}
          currency={org.base_currency}
        />
      </Section>

      <Section title="Personal">
        {text("date_of_birth", "Date of birth", { type: "date" })}
        <Field label="Gender" htmlFor="e-gender" error={errors.gender}>
          <Select id="e-gender" value={values.gender} onChange={set("gender")}>
            <option value="">Not given</option>
            {GENDERS.map((g) => (
              <option key={g.value} value={g.value}>
                {g.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Blood group" htmlFor="e-blood_group" error={errors.blood_group}>
          <Select id="e-blood_group" value={values.blood_group} onChange={set("blood_group")}>
            <option value="">Not given</option>
            {BLOOD_GROUPS.map((b) => (
              <option key={b} value={b}>
                {b}
              </option>
            ))}
          </Select>
        </Field>
        {text("father_or_spouse_name", "Father’s or spouse’s name")}
      </Section>

      <Section title="Contact">
        {text("email", "Personal email", { type: "email" })}
        {text("phone", "Mobile", { type: "tel", maxLength: 20 })}
        <Address label="Current address" id="current_address" values={values} set={set} errors={errors} />
        <Address
          label="Permanent address"
          id="permanent_address"
          values={values}
          set={set}
          errors={errors}
          hint="Empty: same as current"
        />
      </Section>

      <Section title="Emergency contact">
        {text("emergency_contact_name", "Name")}
        {text("emergency_contact_relation", "Relation", { maxLength: 100 })}
        {text("emergency_contact_phone", "Mobile", { type: "tel", maxLength: 20 })}
      </Section>

      <Section title="Identity and bank">
        {text("pan", "PAN", { maxLength: 10, className: "uppercase" })}
        <Field label="Aadhaar" htmlFor="e-aadhaar" hint="Only the last 4 digits are kept">
          <Input
            id="e-aadhaar"
            value={employee.aadhaar_last4 ? `XXXX XXXX ${employee.aadhaar_last4}` : "Not given"}
            disabled
          />
        </Field>
        {text("bank_account_name", "Account holder")}
        {text("bank_account_number", "Account number", { maxLength: 30, inputMode: "numeric" })}
        {text("bank_ifsc", "IFSC", { maxLength: 11, className: "uppercase" })}
      </Section>

      <Field label="Notes" htmlFor="e-notes" hint="Only owners and admins see these" error={errors.notes}>
        <Textarea id="e-notes" rows={3} maxLength={2000} value={values.notes} onChange={set("notes")} />
      </Field>

      <div className="flex gap-3 border-t border-line pt-6">
        <Button type="submit" disabled={pending}>
          {pending ? "Saving…" : "Save"}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

/** Monthly gross salary, with the yearly figure as a hint. */
export function SalaryField({
  value,
  onChange,
  error,
  currency,
  id = "e-monthly_gross",
  required = false,
}: {
  value: string;
  onChange: (e: { target: { value: string } }) => void;
  error?: string;
  currency: string;
  id?: string;
  required?: boolean;
}) {
  const monthly = Number(value);
  const hint =
    monthly > 0
      ? `${formatMoney((monthly * 12).toFixed(2), currency)} a year. Shown in the joining letter and the employee portal.`
      : "Before deductions. Shown in the joining letter and the employee portal.";
  return (
    <Field label={`Monthly gross salary (${currency})`} htmlFor={id} hint={hint} error={error}>
      <Input
        id={id}
        inputMode="decimal"
        value={value}
        onChange={(e) => onChange({ target: { value: e.target.value.replace(/[^\d.]/g, "") } })}
        placeholder="0.00"
        className="font-mono"
        required={required}
      />
    </Field>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="flex flex-col gap-5">
      <legend className="mb-5 text-[11px] uppercase tracking-[0.18em] text-accent">{title}</legend>
      <div className="grid gap-5 md:grid-cols-2">{children}</div>
    </fieldset>
  );
}

function Address({
  label,
  id,
  values,
  set,
  errors,
  hint,
}: {
  label: string;
  id: "current_address" | "permanent_address";
  values: Values;
  set: (key: Key) => (e: { target: { value: string } }) => void;
  errors: Record<string, string>;
  hint?: string;
}) {
  return (
    <div className="md:col-span-2">
      <Field label={label} htmlFor={`e-${id}`} error={errors[id]} hint={hint}>
        <Textarea id={`e-${id}`} rows={2} maxLength={500} value={values[id]} onChange={set(id)} />
      </Field>
    </div>
  );
}

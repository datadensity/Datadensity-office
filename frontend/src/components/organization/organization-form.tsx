"use client";

import { useMemo, useState, type FormEvent } from "react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/field";
import { ApiError } from "@/lib/api/client";
import type { OrganizationInput } from "@/lib/api/organizations";
import { CURRENCIES, allTimeZones } from "@/lib/locale";

interface OrganizationFormProps {
  initial: OrganizationInput;
  submitLabel: string;
  onSubmit: (values: OrganizationInput) => Promise<void>;
  /** Read-only, e.g. for members without permission to edit. */
  readOnly?: boolean;
  /** Only enable submit when something changed (editing). */
  requireChanges?: boolean;
}

export function OrganizationForm({
  initial,
  submitLabel,
  onSubmit,
  readOnly = false,
  requireChanges = false,
}: OrganizationFormProps) {
  const [values, setValues] = useState(initial);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Keep the saved zone selectable even if this browser lists it under another name.
  const timeZones = useMemo(() => {
    const zones = allTimeZones();
    return zones.includes(initial.timezone) ? zones : [initial.timezone, ...zones];
  }, [initial.timezone]);

  const changed =
    values.name.trim() !== initial.name ||
    values.base_currency !== initial.base_currency ||
    values.timezone !== initial.timezone;
  const canSubmit =
    !readOnly && !pending && values.name.trim() !== "" && (!requireChanges || changed);

  const set = (key: keyof OrganizationInput) => (value: string) =>
    setValues((v) => ({ ...v, [key]: value }));

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError(null);
    try {
      await onSubmit({ ...values, name: values.name.trim() });
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 422
          ? "Please check the details and try again."
          : err instanceof Error
            ? err.message
            : "Something went wrong.",
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-6">
      {error && <Alert tone="negative">{error}</Alert>}

      <Field
        label="Organisation name"
        htmlFor="org-name"
        hint="Your company's legal or trading name."
      >
        <Input
          id="org-name"
          value={values.name}
          onChange={(e) => set("name")(e.target.value)}
          maxLength={200}
          required
          disabled={readOnly}
          autoComplete="organization"
        />
      </Field>

      <div className="grid gap-6 sm:grid-cols-2">
        <Field
          label="Base currency"
          htmlFor="org-currency"
          hint="Headline figures on the Overview. Each invoice and expense keeps its own currency; amounts are never converted."
        >
          <Select
            id="org-currency"
            value={values.base_currency}
            onChange={(e) => set("base_currency")(e.target.value)}
            disabled={readOnly}
          >
            {CURRENCIES.map((c) => (
              <option key={c.code} value={c.code}>
                {c.code} · {c.label}
              </option>
            ))}
          </Select>
        </Field>

        <Field
          label="Time zone"
          htmlFor="org-timezone"
          hint="Decides what “today” means for due dates."
        >
          <Select
            id="org-timezone"
            value={values.timezone}
            onChange={(e) => set("timezone")(e.target.value)}
            disabled={readOnly}
          >
            {timeZones.map((tz) => (
              <option key={tz} value={tz}>
                {tz.replaceAll("_", " ")}
              </option>
            ))}
          </Select>
        </Field>
      </div>

      {!readOnly && (
        <div>
          <Button type="submit" disabled={!canSubmit}>
            {pending ? "Saving…" : submitLabel}
          </Button>
        </div>
      )}
    </form>
  );
}

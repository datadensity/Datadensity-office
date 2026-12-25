"use client";

import { useState, type FormEvent } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { SalaryField } from "@/components/hr/employee-form";
import { LinkCard } from "@/components/hr/link-card";
import { useOrganization } from "@/components/session/session-provider";
import { BackLink } from "@/components/ui/back-link";
import { Button, ButtonLink } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { PageHeader } from "@/components/ui/page-header";
import { Panel } from "@/components/ui/panel";
import { fieldErrors } from "@/lib/api/errors";
import { hrApi, type Employee, type OnboardingLink } from "@/lib/api/hr";

export function NewEmployee() {
  const org = useOrganization();
  const [name, setName] = useState("");
  const [designation, setDesignation] = useState("");
  const [department, setDepartment] = useState("");
  const [joining, setJoining] = useState("");
  const [salary, setSalary] = useState("");
  const [email, setEmail] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [key] = useState(() => crypto.randomUUID());
  const [created, setCreated] = useState<{ employee: Employee; link: OnboardingLink } | null>(
    null,
  );
  const errors = fieldErrors(error);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      setCreated(
        await hrApi.create(
          org.id,
          {
            name: name.trim(),
            designation: designation.trim(),
            department: department.trim() || undefined,
            joining_date: joining || undefined,
            monthly_gross: salary.trim(),
            email: email.trim(),
          },
          key,
        ),
      );
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  if (created) {
    const { employee, link } = created;
    return (
      <div className="flex flex-col gap-8">
        <BackLink href="/people">People</BackLink>
        <PageHeader
          eyebrow={employee.employee_code}
          title={employee.name}
          description={`Added as ${employee.designation}. Their details arrive when they fill in the form.`}
        />
        <LinkCard link={link} name={employee.name.split(" ")[0]} />
        <div className="flex gap-3">
          <ButtonLink href={`/people/${employee.id}`}>Open employee</ButtonLink>
          <ButtonLink href="/people" variant="secondary">
            Back to People
          </ButtonLink>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-8">
      <BackLink href="/people">People</BackLink>
      <PageHeader
        title="Add employee"
        description="The name, role, salary and personal email. The onboarding link is emailed to them; they fill in everything else through it: personal and contact details, Aadhaar and PAN, a photo, and their acceptance of the company policies."
      />
      <Panel>
        <form onSubmit={submit} className="flex flex-col gap-8" noValidate>
          <ApiErrorAlert error={error} />
          <div className="grid gap-5 md:grid-cols-2">
            <Field label="Full name" htmlFor="n-name" hint="As on their PAN card" error={errors.name}>
              <Input
                id="n-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={200}
                required
                autoFocus
              />
            </Field>
            <Field label="Role" htmlFor="n-role" hint="e.g. Accountant" error={errors.designation}>
              <Input
                id="n-role"
                value={designation}
                onChange={(e) => setDesignation(e.target.value)}
                maxLength={100}
                required
              />
            </Field>
            <Field
              label="Personal email"
              htmlFor="n-email"
              hint="The onboarding link is emailed here, from your connected Gmail"
              error={errors.email}
            >
              <Input
                id="n-email"
                type="email"
                inputMode="email"
                autoComplete="off"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                maxLength={254}
                required
              />
            </Field>
            <Field label="Department" htmlFor="n-dept" hint="Optional" error={errors.department}>
              <Input
                id="n-dept"
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
                maxLength={100}
              />
            </Field>
            <Field
              label="Joining date"
              htmlFor="n-joining"
              hint="Optional. Printed on the E-ID card and joining letter."
              error={errors.joining_date}
            >
              <Input
                id="n-joining"
                type="date"
                value={joining}
                onChange={(e) => setJoining(e.target.value)}
              />
            </Field>
            <SalaryField
              id="n-salary"
              value={salary}
              onChange={(e) => setSalary(e.target.value)}
              error={errors.monthly_gross}
              currency={org.base_currency}
              required
            />
          </div>
          <div className="flex gap-3 border-t border-line pt-6">
            <Button
              type="submit"
              disabled={
                pending ||
                !name.trim() ||
                !designation.trim() ||
                !email.includes("@") ||
                !(Number(salary) > 0)
              }
            >
              {pending ? "Sending…" : "Add and email the link"}
            </Button>
          </div>
        </form>
      </Panel>
    </div>
  );
}

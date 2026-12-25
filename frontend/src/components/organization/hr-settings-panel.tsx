"use client";

import { useState, type FormEvent } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input, Textarea } from "@/components/ui/field";
import { Panel } from "@/components/ui/panel";
import { hrApi, hrFieldErrors, type HrProfile, type HrSettings } from "@/lib/api/hr";
import { useResource } from "@/lib/use-resource";

const MAX_POLICIES = 20_000;

/** The policies new employees accept, and who signs the joining letter (D-048). */
export function HrSettingsPanel() {
  const org = useOrganization();
  const settings = useResource(() => hrApi.settings(org.id), `hr-settings:${org.id}`);
  return (
    <Panel title="HR">
      {settings.data ? (
        <HrSettingsForm
          // Remount after a save so the form compares against the saved values.
          key={`${settings.data.policies_version}${settings.data.signatory_name}${settings.data.signatory_title}${settings.data.basic_percent}/${settings.data.hra_percent}`}
          settings={settings.data}
          onSaved={settings.set}
        />
      ) : settings.error ? (
        <ApiErrorAlert error={settings.error} />
      ) : (
        <p className="text-[13px] text-muted">Loading…</p>
      )}
    </Panel>
  );
}

function HrSettingsForm({
  settings,
  onSaved,
}: {
  settings: HrSettings;
  onSaved: (s: HrSettings) => void;
}) {
  const org = useOrganization();
  const [policies, setPolicies] = useState(settings.policies);
  const [name, setName] = useState(settings.profile.signatory_name ?? "");
  const [title, setTitle] = useState(settings.profile.signatory_title ?? "");
  const [basic, setBasic] = useState(String(settings.basic_percent));
  const [hra, setHra] = useState(String(settings.hra_percent));
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const errors = hrFieldErrors(error);
  const changed =
    policies.trim() !== settings.policies.trim() ||
    name.trim() !== (settings.profile.signatory_name ?? "") ||
    title.trim() !== (settings.profile.signatory_title ?? "") ||
    basic !== String(settings.basic_percent) ||
    hra !== String(settings.hra_percent);
  const split = {
    basic_percent: basic === "" ? null : Number(basic),
    hra_percent: hra === "" ? null : Number(hra),
  };
  const special = 100 - (Number(basic) || 0) - (Number(hra) || 0);

  async function save(profile: HrProfile) {
    setPending(true);
    setError(null);
    setDone(false);
    try {
      onSaved(await hrApi.saveSettings(org.id, profile));
      setDone(true);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const untouched = settings.uses_default_policies && policies.trim() === settings.policies.trim();
    void save({
      // Unchanged template: keep following it, so improvements to it reach you.
      policies: untouched ? null : policies,
      signatory_name: name,
      signatory_title: title,
      ...split,
    });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-6">
      <p className="text-[13px] leading-relaxed text-muted">
        New employees read and accept these policies in the onboarding form, and they are
        attached to the joining letter as Annexure A. Each employee&rsquo;s acceptance is recorded
        with the version they saw.
      </p>
      {settings.uses_default_policies && (
        <Alert>
          This is Datadensity office&rsquo;s starting template, written for Indian companies. Have it
          reviewed by your lawyer or CA and adjust it to how your company works before you rely on
          it.
        </Alert>
      )}
      {done && <Alert tone="positive">Saved. New onboarding links show this version.</Alert>}
      <ApiErrorAlert error={error} />

      <div className="grid gap-6 sm:grid-cols-2">
        <Field
          label="Joining letter signed by"
          htmlFor="hr-signatory"
          hint={`Empty: ${settings.signatory_name}`}
          error={errors.signatory_name}
        >
          <Input
            id="hr-signatory"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder={settings.signatory_name}
            maxLength={100}
          />
        </Field>
        <Field
          label="Their title"
          htmlFor="hr-title"
          hint={`Empty: ${settings.signatory_title}`}
          error={errors.signatory_title}
        >
          <Input
            id="hr-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder={settings.signatory_title}
            maxLength={100}
          />
        </Field>
      </div>

      <div className="flex flex-col gap-3">
        <span className="text-[11px] uppercase tracking-[0.16em] text-muted">Salary on payslips</span>
        <div className="grid gap-6 sm:grid-cols-3">
          <Field label="Basic" htmlFor="hr-basic" hint="% of the month's pay" error={errors.basic_percent}>
            <Input
              id="hr-basic"
              type="number"
              min={1}
              max={100}
              value={basic}
              onChange={(e) => setBasic(e.target.value)}
            />
          </Field>
          <Field label="HRA" htmlFor="hr-hra" hint="% of the month's pay" error={errors.hra_percent}>
            <Input
              id="hr-hra"
              type="number"
              min={0}
              max={100}
              value={hra}
              onChange={(e) => setHra(e.target.value)}
            />
          </Field>
          <Field label="Special allowance" htmlFor="hr-special" hint="The rest" error={errors.form}>
            <Input id="hr-special" value={special >= 0 ? `${special}%` : "—"} disabled />
          </Field>
        </div>
        <p className="text-[12px] text-faint">
          Only how the payslip splits the salary. Under the new tax regime the split does not change
          the tax.
        </p>
      </div>

      <Field
        label="Terms and policies"
        htmlFor="hr-policies"
        hint={`${policies.length.toLocaleString()} / ${MAX_POLICIES.toLocaleString()} characters · version ${settings.policies_version}`}
        error={errors.policies}
      >
        <Textarea
          id="hr-policies"
          rows={18}
          maxLength={MAX_POLICIES}
          value={policies}
          onChange={(e) => setPolicies(e.target.value)}
          className="font-mono text-[12px]"
        />
      </Field>

      <div className="flex flex-wrap gap-3">
        <Button type="submit" disabled={pending || !changed || !policies.trim()}>
          {pending ? "Saving…" : "Save"}
        </Button>
        {!settings.uses_default_policies && (
          <Button
            variant="ghost"
            disabled={pending}
            onClick={() =>
              void save({ policies: null, signatory_name: name, signatory_title: title, ...split })
            }
          >
            Go back to the starting template
          </Button>
        )}
      </div>
    </form>
  );
}

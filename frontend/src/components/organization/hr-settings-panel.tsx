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
          key={settings.data.policies_version + settings.data.signatory_name + settings.data.signatory_title}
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
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const errors = hrFieldErrors(error);
  const changed =
    policies.trim() !== settings.policies.trim() ||
    name.trim() !== (settings.profile.signatory_name ?? "") ||
    title.trim() !== (settings.profile.signatory_title ?? "");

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
          This is LedgerPilot&rsquo;s starting template, written for Indian companies. Have it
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
              void save({ policies: null, signatory_name: name, signatory_title: title })
            }
          >
            Go back to the starting template
          </Button>
        )}
      </div>
    </form>
  );
}

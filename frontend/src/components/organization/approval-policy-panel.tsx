"use client";

import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization, useSession } from "@/components/session/session-provider";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { Panel } from "@/components/ui/panel";
import { ApiError } from "@/lib/api/client";
import { updateOrganization, type Approvers } from "@/lib/api/organizations";

const APPROVERS = [
  { value: "MANAGERS", label: "Owner and admins" },
  { value: "OWNERS", label: "Owner only" },
] as const satisfies readonly { value: Approvers; label: string }[];

const SELF = [
  { value: "yes", label: "Allowed" },
  { value: "no", label: "Second person" },
] as const;

/** Who approves (backend app/approvals/policy.py). The owner alone changes it. */
export function ApprovalPolicyPanel() {
  const org = useOrganization();
  const { refresh } = useSession();
  const owner = org.role === "OWNER";
  const [approvers, setApprovers] = useState<Approvers>(org.approvers);
  const [self, setSelf] = useState<"yes" | "no">(org.self_approval ? "yes" : "no");
  const [error, setError] = useState<unknown>(null);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const changed = approvers !== org.approvers || (self === "yes") !== org.self_approval;

  async function save() {
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      await updateOrganization(org.id, {
        approvers,
        self_approval: self === "yes",
        version: org.version,
      });
      await refresh();
      setSaved(true);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) await refresh();
      setError(err);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Panel title="Approvals">
      <div className="flex flex-col gap-5 text-[13px]">
        {saved && <Alert tone="positive">Saved.</Alert>}
        <ApiErrorAlert error={error} />
        <div className="flex flex-col gap-2">
          <span className="text-[11px] uppercase tracking-[0.16em] text-muted">Who approves</span>
          {owner ? (
            <Segmented
              label="Who approves"
              options={APPROVERS}
              value={approvers}
              onChange={setApprovers}
            />
          ) : (
            <span className="text-fg">
              {APPROVERS.find((a) => a.value === org.approvers)?.label}
            </span>
          )}
        </div>
        <div className="flex flex-col gap-2">
          <span className="text-[11px] uppercase tracking-[0.16em] text-muted">
            Approving your own submissions
          </span>
          {owner ? (
            <Segmented
              label="Approving your own submissions"
              options={SELF}
              value={self}
              onChange={setSelf}
            />
          ) : (
            <span className="text-fg">
              {org.self_approval ? "Allowed" : "A second person approves"}
            </span>
          )}
          <p className="text-[12px] leading-relaxed text-faint">
            With &ldquo;Second person&rdquo;, whoever submits an invoice or expense can&apos;t
            approve it; someone else with approval rights must. Members never approve.
          </p>
        </div>
        {owner ? (
          <Button variant="secondary" disabled={!changed || saving} onClick={() => void save()}>
            Save approval rules
          </Button>
        ) : (
          <p className="text-[12px] text-faint">Only the owner changes approval rules.</p>
        )}
      </div>
    </Panel>
  );
}

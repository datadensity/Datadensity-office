"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization, useSession } from "@/components/session/session-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Select } from "@/components/ui/field";
import { Panel } from "@/components/ui/panel";
import {
  canManage,
  changeMemberRole,
  invite,
  listInvitations,
  listMembers,
  removeMember,
  revokeInvitation,
  type Member,
  type Role,
} from "@/lib/api/organizations";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

const ROLE_LABEL: Record<Role, string> = { OWNER: "Owner", ADMIN: "Admin", MEMBER: "Member" };

/**
 * Members, roles and invitations. Rules mirror backend organization_service.py:
 * the owner changes roles; owners and admins invite and remove members; only
 * the owner invites or removes admins; anyone but the owner may leave.
 */
export function TeamPanel() {
  const org = useOrganization();
  const { user, refresh } = useSession();
  const router = useRouter();
  const manager = canManage(org.role);
  const owner = org.role === "OWNER";
  const members = useResource(() => listMembers(org.id), `members:${org.id}`);
  const invitations = useResource(
    () => (manager ? listInvitations(org.id) : Promise.resolve([])),
    `invitations:${org.id}:${manager}`,
  );
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function act(write: () => Promise<unknown>, after: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await write();
      await after();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const mayRemove = (m: Member) =>
    m.role !== "OWNER" &&
    (m.email === user.email || owner || (org.role === "ADMIN" && m.role === "MEMBER"));

  const remove = (m: Member) => {
    const leaving = m.email === user.email;
    const question = leaving
      ? `Leave ${org.name}? You'll lose access until you're invited again.`
      : `Remove ${m.name ?? m.email} from ${org.name}?`;
    if (!confirm(question)) return;
    void act(
      () => removeMember(org.id, m.user_id),
      async () => {
        if (!leaving) return members.reload();
        await refresh();
        router.push("/");
      },
    );
  };

  return (
    <Panel title="Team">
      <div className="flex flex-col gap-5">
        <ApiErrorAlert error={error ?? members.error ?? invitations.error} />
        {!members.data ? (
          <p className="text-[13px] text-faint">Loading…</p>
        ) : (
          <ul className="divide-y divide-line border-y border-line">
            {members.data.map((m) => (
              <li key={m.user_id} className="flex items-center justify-between gap-3 py-3">
                <div className="flex min-w-0 flex-col gap-0.5">
                  <span className="truncate text-[13px] text-fg">{m.name ?? m.email}</span>
                  <span className="truncate text-[11px] text-faint">
                    {m.email} · joined {formatDate(m.joined_at)}
                  </span>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  {owner && m.role !== "OWNER" ? (
                    <Select
                      aria-label={`Role of ${m.email}`}
                      className="h-8 w-28 text-[12px]"
                      value={m.role}
                      disabled={busy}
                      onChange={(e) =>
                        void act(
                          () => changeMemberRole(org.id, m.user_id, e.target.value as "ADMIN"),
                          members.reload,
                        )
                      }
                    >
                      <option value="ADMIN">Admin</option>
                      <option value="MEMBER">Member</option>
                    </Select>
                  ) : (
                    <Badge tone={m.role === "OWNER" ? "accent" : "neutral"}>
                      {ROLE_LABEL[m.role]}
                    </Badge>
                  )}
                  {mayRemove(m) && (
                    <Button
                      variant="ghost"
                      className="h-8 px-2 text-[12px]"
                      disabled={busy}
                      onClick={() => remove(m)}
                    >
                      {m.email === user.email ? "Leave" : "Remove"}
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}

        {manager && (invitations.data?.length ?? 0) > 0 && (
          <div className="flex flex-col gap-2">
            <span className="text-[11px] uppercase tracking-[0.16em] text-muted">Invited</span>
            <ul className="divide-y divide-line">
              {invitations.data?.map((i) => (
                <li key={i.id} className="flex items-center justify-between gap-3 py-2">
                  <div className="flex min-w-0 flex-col gap-0.5">
                    <span className="truncate text-[13px] text-fg">{i.email}</span>
                    <span className="text-[11px] text-faint">
                      {ROLE_LABEL[i.role]} · until {formatDate(i.expires_at)}
                    </span>
                  </div>
                  <Button
                    variant="ghost"
                    className="h-8 px-2 text-[12px]"
                    disabled={busy}
                    onClick={() =>
                      void act(() => revokeInvitation(org.id, i.id), invitations.reload)
                    }
                  >
                    Revoke
                  </Button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {manager && (
          <InviteForm
            ownerView={owner}
            busy={busy}
            onInvite={(email, role) => act(() => invite(org.id, email, role), invitations.reload)}
          />
        )}
      </div>
    </Panel>
  );
}

function InviteForm({
  ownerView,
  busy,
  onInvite,
}: {
  ownerView: boolean;
  busy: boolean;
  onInvite: (email: string, role: "ADMIN" | "MEMBER") => Promise<void>;
}) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"ADMIN" | "MEMBER">("MEMBER");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!email.trim()) return;
    await onInvite(email.trim(), role);
    setEmail("");
  };
  return (
    <form
      onSubmit={(e) => void submit(e)}
      className="flex flex-col gap-3 border-t border-line pt-4"
    >
      <Field
        label="Invite by email"
        htmlFor="invite-email"
        hint="They join when they next sign in with Google using this address. While your Google sign-in is in testing, add them as a test user in Google Cloud too."
      >
        <Input
          id="invite-email"
          type="email"
          required
          placeholder="name@company.com"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
      </Field>
      <div className="flex gap-3">
        <Select
          aria-label="Role"
          className="w-32"
          value={role}
          onChange={(e) => setRole(e.target.value as "ADMIN" | "MEMBER")}
        >
          <option value="MEMBER">Member</option>
          {ownerView && <option value="ADMIN">Admin</option>}
        </Select>
        <Button
          type="submit"
          variant="secondary"
          disabled={busy || !email.trim()}
          className="flex-1"
        >
          Invite
        </Button>
      </div>
    </form>
  );
}

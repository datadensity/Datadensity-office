"use client";

import { FeedbackDialog } from "@/components/layout/feedback-dialog";
import { useSession } from "@/components/session/session-provider";

/** Organisation, signed-in user, feedback and sign-out, at the foot of the sidebar. */
export function AccountMenu() {
  const { user, organization, signOut } = useSession();

  return (
    <div className="flex flex-col gap-3">
      <div className="flex min-w-0 flex-col gap-1">
        {organization && <span className="truncate text-[13px] text-fg">{organization.name}</span>}
        <span className="truncate text-[11px] text-muted" title={user.email}>
          {user.email}
        </span>
      </div>
      {organization && <FeedbackDialog organizationId={organization.id} />}
      <button
        type="button"
        onClick={() => void signOut()}
        className="self-start text-[11px] uppercase tracking-[0.16em] text-faint transition-colors hover:text-accent"
      >
        Sign out
      </button>
    </div>
  );
}

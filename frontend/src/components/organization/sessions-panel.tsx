"use client";

import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/ui/panel";
import { sessionsApi, type SignedInSession } from "@/lib/api/auth";
import { formatDateTime, formatRelative } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

/** Your signed-in browsers; sign out one you don't recognise, or all others. */
export function SessionsPanel() {
  const sessions = useResource(sessionsApi.list, "sessions");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const others = (sessions.data ?? []).filter((s) => !s.current);

  async function act(key: string, action: () => Promise<unknown>, done: string) {
    setPending(key);
    setError(null);
    setNotice(null);
    try {
      await action();
      await sessions.reload();
      setNotice(done);
    } catch (err) {
      setError(err);
    } finally {
      setPending(null);
    }
  }

  return (
    <Panel title="Signed-in devices">
      <div className="flex flex-col gap-4 text-[13px]">
        {notice && <Alert tone="positive">{notice}</Alert>}
        <ApiErrorAlert error={error ?? sessions.error} />
        <ul className="flex flex-col divide-y divide-line border-y border-line">
          {(sessions.data ?? []).map((s) => (
            <SessionRow
              key={s.id}
              session={s}
              busy={pending === s.id}
              onEnd={() => act(s.id, () => sessionsApi.end(s.id), "That device was signed out.")}
            />
          ))}
        </ul>
        <p className="text-[12px] text-faint">
          Sessions end after 3 days without use, and after 14 days in any case.
        </p>
        {others.length > 0 && (
          <Button
            variant="secondary"
            className="w-full"
            disabled={pending !== null}
            onClick={() =>
              act("others", sessionsApi.endOthers, "Every other device was signed out.")
            }
          >
            Sign out everywhere else
          </Button>
        )}
      </div>
    </Panel>
  );
}

function SessionRow({
  session,
  busy,
  onEnd,
}: {
  session: SignedInSession;
  busy: boolean;
  onEnd: () => void;
}) {
  const seen = session.last_seen_at ?? session.created_at;
  return (
    <li className="flex items-center justify-between gap-4 py-3">
      <div className="flex min-w-0 flex-col gap-1">
        <span className="flex items-center gap-2 text-fg">
          {session.device}
          {session.current && (
            <span className="text-[10px] uppercase tracking-[0.16em] text-accent">
              This browser
            </span>
          )}
        </span>
        <span className="text-[12px] text-muted" title={formatDateTime(seen)}>
          Active {formatRelative(seen)} · signed in {formatRelative(session.created_at)}
        </span>
      </div>
      {!session.current && (
        <Button variant="ghost" disabled={busy} onClick={onEnd}>
          Sign out
        </Button>
      )}
    </li>
  );
}

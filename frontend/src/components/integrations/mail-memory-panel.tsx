"use client";

import Link from "next/link";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { mailMemoryApi } from "@/lib/api/mail-memory";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

/** What the mail memory holds (D-056), and forgetting it (owner). */
export function MailMemoryPanel({
  orgId,
  gmailConnected,
}: {
  orgId: string;
  gmailConnected: boolean;
}) {
  const memory = useResource(() => mailMemoryApi.get(orgId), `mail-memory:${orgId}`);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const m = memory.data;

  if (!m) return <ApiErrorAlert error={memory.error} />;
  if (!m.enabled) {
    return <Alert>Mail search is turned off on this server (MAIL_MEMORY_ENABLED=false).</Alert>;
  }

  async function forget() {
    if (
      !confirm(
        "Forget the mail memory? The copilot can no longer search the emails stored so far. " +
          "Nothing is deleted from Gmail, and new mail is kept again from now on.",
      )
    )
      return;
    setPending(true);
    setError(null);
    try {
      await mailMemoryApi.forget(orgId);
      await memory.reload();
      setNotice("The mail memory was cleared.");
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {notice && <Alert tone="positive">{notice}</Alert>}
      <ApiErrorAlert error={error} />
      <p className="text-[13px] text-muted">
        Every new email in the connected mailbox, from the day Gmail was connected, with the text
        of its PDFs and what the document reader found in its documents. Ask for it in the{" "}
        <Link href="/copilot" className="text-accent underline underline-offset-4">
          Copilot
        </Link>
        , for example &ldquo;invoices over 2.5 lakh from my email&rdquo;. Older mail isn&apos;t
        copied: the Copilot searches it in Gmail by words.
      </p>
      <dl className="grid grid-cols-2 border-l border-t border-line sm:grid-cols-4">
        <Figure label="Emails" value={String(m.emails)} />
        <Figure label="Documents read" value={String(m.documents)} />
        <Figure label="Since" value={m.since ? formatDate(m.since) : "—"} />
        <div className="border-b border-r border-line px-4 py-3">
          <dt className="text-[10px] uppercase tracking-[0.16em] text-faint">Search</dt>
          <dd className="mt-1.5">
            {m.by_meaning ? (
              <Badge tone="positive">By meaning and words</Badge>
            ) : (
              <Badge>By words</Badge>
            )}
          </dd>
        </div>
      </dl>
      {!m.by_meaning && (
        <p className="text-[12px] text-faint">
          Search by meaning needs a Voyage AI key on the server (VOYAGE_API_KEY; see
          docs/setup.md).
        </p>
      )}
      {!gmailConnected && <Alert>Connect Gmail above to start keeping new mail.</Alert>}
      {!m.can_search && <Alert>Owners and admins can search the company&apos;s email.</Alert>}
      {m.can_forget && m.emails > 0 && (
        <div>
          <Button variant="secondary" disabled={pending} onClick={() => void forget()}>
            Forget mail memory
          </Button>
        </div>
      )}
    </div>
  );
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="border-b border-r border-line px-4 py-3">
      <dt className="text-[10px] uppercase tracking-[0.16em] text-faint">{label}</dt>
      <dd className="mt-1 text-[17px] tabular-nums text-fg">{value}</dd>
    </div>
  );
}

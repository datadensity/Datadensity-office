"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  memoryApi,
  type CompanyMemory,
  type MemoryImport,
  type MemorySource,
} from "@/lib/api/mail-memory";
import { formatDate } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

/** How often the counts are refreshed while the past is coming in. */
const POLL_MS = 5000;

const SOURCE_LABEL: Record<MemorySource, string> = {
  email: "Past email",
  slack: "Past Slack messages",
  records: "Documents and chats already in the app",
};

const total = (m: CompanyMemory) => m.emails + m.slack + m.whatsapp + m.files;

/** What the company memory holds (D-058), bringing the past in, and forgetting it. */
export function CompanyMemoryPanel({
  orgId,
  connections,
}: {
  orgId: string;
  /** Changes when a channel is connected or disconnected: the counts are read again. */
  connections: string;
}) {
  const memory = useResource(() => memoryApi.get(orgId), `memory:${orgId}:${connections}`);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const m = memory.data;
  const reload = memory.reload;

  const running = Boolean(m?.imports.some((i) => i.state === "running"));
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => void reload(), POLL_MS);
    return () => clearInterval(timer);
  }, [running, reload]);

  if (!m) return <ApiErrorAlert error={memory.error} />;
  if (!m.enabled) {
    return (
      <Alert>The company memory is turned off on this server (MAIL_MEMORY_ENABLED=false).</Alert>
    );
  }

  /** Runs a change, shows what it returns as the notice, and reads the counts again. */
  async function act(change: () => Promise<string>) {
    setPending(true);
    setError(null);
    setNotice(null);
    try {
      setNotice(await change());
    } catch (err) {
      setError(err);
    } finally {
      await reload();
      setPending(false);
    }
  }

  const importPast = () =>
    act(async () => {
      await memoryApi.importPast(orgId);
      return "Bringing the past in. You can leave this page.";
    });

  const addChats = (files: File[]) =>
    act(async () => {
      const added: string[] = [];
      for (const f of files) {
        const chat = await memoryApi.addWhatsAppChat(orgId, f);
        added.push(
          `${chat.name}: ${chat.messages.toLocaleString()} messages, ` +
            `${formatDate(chat.first)} to ${formatDate(chat.last)}.`,
        );
      }
      return `Added ${added.join(" ")}`;
    });

  function forget() {
    const ok = confirm(
      "Forget the company memory? The copilot can no longer search the emails, chats and " +
        "documents kept so far, including WhatsApp chats you added from a file. Nothing is " +
        "deleted from Gmail, Slack, WhatsApp or Documents, and new messages are kept again " +
        "from now on.",
    );
    if (!ok) return;
    void act(async () => {
      await memoryApi.forget(orgId);
      return "The company memory was cleared.";
    });
  }

  return (
    <div className="flex flex-col gap-5">
      {notice && <Alert tone="positive">{notice}</Alert>}
      <ApiErrorAlert error={error} />
      <p className="text-[13px] text-muted">
        Email (received and sent), Slack channels, WhatsApp and every document, kept as they come
        and from {m.history_years ? `the last ${m.history_years} years` : "the very start"}. Ask
        for anything in the{" "}
        <Link href="/copilot" className="text-accent underline underline-offset-4">
          Copilot
        </Link>
        , for example &ldquo;what did we agree with Globex about the discount?&rdquo; Past messages
        are only searchable: they never appear in the Inbox or Documents.
      </p>

      <dl className="grid grid-cols-2 border-l border-t border-line sm:grid-cols-4">
        <Figure label="Emails">{m.emails.toLocaleString()}</Figure>
        <Figure label="Slack messages">{m.slack.toLocaleString()}</Figure>
        <Figure label="WhatsApp">{m.whatsapp.toLocaleString()}</Figure>
        <Figure label="Other files">{m.files.toLocaleString()}</Figure>
        <Figure label="Amounts known">{m.documents.toLocaleString()}</Figure>
        <Figure label="Goes back to">{m.since ? formatDate(m.since) : "—"}</Figure>
        <Figure label="Search" wide>
          {m.by_meaning ? (
            <Badge tone="positive">By meaning and words</Badge>
          ) : (
            <Badge>By words</Badge>
          )}
        </Figure>
      </dl>
      {!m.by_meaning && (
        <p className="text-[12px] text-faint">
          Search by meaning needs a Voyage AI key on the server (VOYAGE_API_KEY; see
          docs/setup.md).
        </p>
      )}

      {m.imports.length > 0 && (
        <ul className="divide-y divide-line border-y border-line">
          {m.imports.map((i) => (
            <ImportRow key={i.source} item={i} />
          ))}
        </ul>
      )}
      {!m.can_search && <Alert>Owners and admins can search the company memory.</Alert>}

      {m.can_search && (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <Button
              variant="secondary"
              disabled={pending || running}
              onClick={() => void importPast()}
            >
              {running ? "Importing the past…" : "Import the past again"}
            </Button>
            <Button
              variant="secondary"
              disabled={pending}
              onClick={() => file.current?.click()}
            >
              Add a WhatsApp chat
            </Button>
            {m.can_forget && total(m) > 0 && (
              <Button variant="danger" disabled={pending} onClick={forget}>
                Forget everything
              </Button>
            )}
            <input
              ref={file}
              type="file"
              accept=".txt,.zip"
              multiple
              className="sr-only"
              tabIndex={-1}
              aria-hidden
              data-testid="whatsapp-export"
              onChange={(e) => {
                const files = Array.from(e.target.files ?? []);
                e.target.value = "";
                if (files.length) void addChats(files);
              }}
            />
          </div>
          <p className="text-[12px] text-faint">
            WhatsApp lets an app see only messages sent to the business number. For older chats,
            groups and personal numbers: open the chat on the phone, choose{" "}
            <span className="text-muted">Export chat</span>, and add the file here. Adding a newer
            export of the same chat only adds what is new.
          </p>
        </>
      )}
    </div>
  );
}

function ImportRow({ item }: { item: MemoryImport }) {
  const progress = [
    `${item.imported.toLocaleString()} added`,
    item.reached ? `back to ${formatDate(item.reached)}` : null,
  ]
    .filter(Boolean)
    .join(" · ");
  const detail = {
    running: progress,
    done: progress,
    stopped: "Stopped when the memory was cleared.",
    full: `${progress}. Paused: the memory has reached its size limit (MEMORY_MAX_MB). New messages are still kept.`,
    error: item.error ?? "Something went wrong. It is tried again by itself.",
  }[item.state];
  return (
    <li className="flex flex-col gap-1 py-3 sm:flex-row sm:items-baseline sm:justify-between sm:gap-6">
      <span className="flex shrink-0 items-center gap-3 text-[13px] text-fg">
        {SOURCE_LABEL[item.source]}
        <StateBadge state={item.state} />
      </span>
      <span className="text-[12px] text-muted sm:text-right">{detail}</span>
    </li>
  );
}

function StateBadge({ state }: { state: MemoryImport["state"] }) {
  if (state === "running") return <Badge tone="accent">Importing</Badge>;
  if (state === "done") return <Badge tone="positive">Complete</Badge>;
  if (state === "stopped") return <Badge>Stopped</Badge>;
  return <Badge tone="negative">{state === "full" ? "Full" : "Needs attention"}</Badge>;
}

function Figure({
  label,
  wide = false,
  children,
}: {
  label: string;
  wide?: boolean;
  children: ReactNode;
}) {
  return (
    <div className={`border-b border-r border-line px-4 py-3 ${wide ? "col-span-2" : ""}`}>
      <dt className="text-[10px] uppercase tracking-[0.16em] text-faint">{label}</dt>
      <dd className="mt-1 text-[17px] tabular-nums text-fg">{children}</dd>
    </div>
  );
}

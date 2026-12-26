"use client";

import { useState, type FormEvent, type MouseEvent, type ReactNode } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClass } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { useSession } from "@/components/session/session-provider";
import {
  CHANNEL_LABEL,
  channelsApi,
  gmailConnectUrl,
  slackConnectUrl,
  type Channel,
  type ChannelsOverview,
  type Connection,
} from "@/lib/api/channels";
import { formatDateTime } from "@/lib/locale";
import { oauthErrorMessage } from "@/lib/oauth-errors";
import type { Resource } from "@/lib/use-resource";

const DESCRIPTION: Record<Channel, string> = {
  GMAIL:
    "One mailbox for the whole organisation: its new mail is read (bills and receipts are filed; members' instructions become drafts), and HR emails are sent from it.",
  SLACK:
    "Members message the Datadensity office app or mention it. Approvers get requests with Approve and Reject buttons.",
  WHATSAPP:
    "Your WhatsApp Business number. Members send bills, photos and instructions; approvers can decide from WhatsApp.",
};

/** Shown when the server can't offer a channel (see docs/setup.md). */
const UNAVAILABLE: Record<Channel, string> = {
  GMAIL: "Gmail is turned off on this server (GMAIL_ENABLED=false).",
  SLACK: "The server has no Slack app credentials yet. See docs/setup.md (Slack).",
  WHATSAPP: "The server has no WhatsApp app credentials yet. See docs/setup.md (WhatsApp).",
};

interface ChannelsPanelProps {
  orgId: string;
  overview: Resource<ChannelsOverview>;
  /** `?connected=` and `?error=` from a connect redirect. */
  connected?: string | null;
  errorCode?: string | null;
}

/** Gmail, Slack and WhatsApp: status, connect and disconnect (owners and admins). */
export function ChannelsPanel({ orgId, overview, connected, errorCode }: ChannelsPanelProps) {
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(
    connected
      ? `${CHANNEL_LABEL[connected.toUpperCase() as Channel] ?? "Channel"} connected.`
      : null,
  );
  const [pending, setPending] = useState(false);
  const { user } = useSession();
  const data = overview.data;
  const redirectError = oauthErrorMessage(errorCode ?? null);

  async function act(write: () => Promise<unknown>, done?: string) {
    setPending(true);
    setError(null);
    setNotice(null);
    try {
      await write();
      await overview.reload();
      if (done) setNotice(done);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  function disconnect(channel: Channel) {
    if (!confirm(`Disconnect ${CHANNEL_LABEL[channel]}? New messages will no longer arrive.`))
      return;
    void act(
      () => channelsApi.disconnect(orgId, channel),
      `${CHANNEL_LABEL[channel]} disconnected.`,
    );
  }

  /** Swapping someone else's mailbox for yours changes whose mail is read and who HR
   * emails come from, so it is confirmed with both addresses named (D-055). */
  function confirmReplace(e: MouseEvent<HTMLAnchorElement>, current: Connection) {
    const ok = confirm(
      `Replace ${current.display_name} with your mailbox, ${user.email}?\n\n` +
        `From then on Datadensity office reads ${user.email} instead, and HR emails ` +
        `(onboarding links, payslips, claim updates) are sent from that address.`,
    );
    if (!ok) e.preventDefault();
  }

  if (!data) return <ApiErrorAlert error={overview.error} />;
  const by = Object.fromEntries(data.connections.map((c) => [c.channel, c])) as Partial<
    Record<Channel, Connection>
  >;
  const manage = data.can_manage;

  return (
    <div className="flex flex-col gap-5">
      {redirectError && <Alert tone="negative">{redirectError}</Alert>}
      {notice && <Alert tone="positive">{notice}</Alert>}
      <ApiErrorAlert error={error} />
      {!manage && <Alert>Owners and admins connect channels.</Alert>}

      <ul className="divide-y divide-line border-y border-line">
        <ChannelRow
          channel="GMAIL"
          connection={by.GMAIL}
          available={data.available.gmail}
          detail={
            by.GMAIL &&
            [
              by.GMAIL.connected_by && by.GMAIL.connected_by !== by.GMAIL.display_name
                ? `connected by ${by.GMAIL.connected_by}`
                : null,
              by.GMAIL.last_sync_at
                ? `Last checked ${formatDateTime(by.GMAIL.last_sync_at)}`
                : "Waiting for the first check",
            ]
              .filter(Boolean)
              .join(" · ")
          }
          actions={
            manage &&
            (by.GMAIL ? (
              <>
                <Button
                  variant="secondary"
                  disabled={pending}
                  onClick={() =>
                    void act(() => channelsApi.syncGmail(orgId), "Checking the mailbox now.")
                  }
                >
                  Check now
                </Button>
                {by.GMAIL.connected_by_me ? (
                  <a href={gmailConnectUrl(orgId)} className={buttonClass("secondary")}>
                    Reconnect
                  </a>
                ) : (
                  <a
                    href={gmailConnectUrl(orgId, "/integrations", true)}
                    className={buttonClass("secondary")}
                    onClick={(e) => confirmReplace(e, by.GMAIL!)}
                  >
                    Use my mailbox instead
                  </a>
                )}
                <Button variant="secondary" disabled={pending} onClick={() => disconnect("GMAIL")}>
                  Disconnect
                </Button>
              </>
            ) : (
              <a href={gmailConnectUrl(orgId)} className={buttonClass("primary")}>
                Connect Gmail
              </a>
            ))
          }
        />
        <ChannelRow
          channel="SLACK"
          connection={by.SLACK}
          available={data.available.slack}
          actions={
            manage &&
            (by.SLACK ? (
              <>
                <a href={slackConnectUrl(orgId)} className={buttonClass("secondary")}>
                  Reconnect
                </a>
                <Button variant="secondary" disabled={pending} onClick={() => disconnect("SLACK")}>
                  Disconnect
                </Button>
              </>
            ) : (
              <a href={slackConnectUrl(orgId)} className={buttonClass("primary")}>
                Add to Slack
              </a>
            ))
          }
        />
        <ChannelRow
          channel="WHATSAPP"
          connection={by.WHATSAPP}
          available={data.available.whatsapp}
          detail={
            by.WHATSAPP &&
            [
              by.WHATSAPP.settings.display_number,
              by.WHATSAPP.settings.template_name
                ? `template ${by.WHATSAPP.settings.template_name}`
                : "no approval template",
            ]
              .filter(Boolean)
              .join(" · ")
          }
          actions={
            manage &&
            by.WHATSAPP && (
              <Button variant="secondary" disabled={pending} onClick={() => disconnect("WHATSAPP")}>
                Disconnect
              </Button>
            )
          }
        >
          {manage && data.available.whatsapp && (
            <WhatsAppForm
              orgId={orgId}
              connection={by.WHATSAPP}
              onSaved={async () => {
                await overview.reload();
                setNotice("WhatsApp saved.");
              }}
            />
          )}
        </ChannelRow>
      </ul>

      {manage && Object.keys(data.webhooks).length > 0 && (
        <details className="group text-[12px]">
          <summary className="cursor-pointer select-none text-muted hover:text-fg">
            Addresses for the Slack and Meta app settings
          </summary>
          <dl className="mt-3 flex flex-col gap-3">
            {Object.entries(WEBHOOK_LABEL).map(([key, label]) =>
              data.webhooks[key] ? (
                <div key={key} className="flex flex-col gap-1">
                  <dt className="text-[10px] uppercase tracking-[0.16em] text-faint">{label}</dt>
                  <dd className="select-all break-all font-mono text-[12px] text-fg">
                    {data.webhooks[key]}
                  </dd>
                </div>
              ) : null,
            )}
          </dl>
        </details>
      )}
    </div>
  );
}

const WEBHOOK_LABEL: Record<string, string> = {
  slack_redirect: "Slack · OAuth redirect URL",
  slack_events: "Slack · Event Subscriptions request URL",
  slack_interactions: "Slack · Interactivity request URL",
  whatsapp: "WhatsApp · Webhook callback URL",
};

interface ChannelRowProps {
  channel: Channel;
  connection: Connection | undefined;
  available: boolean;
  detail?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
}

function ChannelRow({
  channel,
  connection,
  available,
  detail,
  actions,
  children,
}: ChannelRowProps) {
  return (
    <li className="flex flex-col gap-4 py-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1.5">
          <div className="flex items-center gap-3">
            <span className="text-fg">{CHANNEL_LABEL[channel]}</span>
            {connection ? (
              connection.status === "ERROR" ? (
                <Badge tone="negative">Needs attention</Badge>
              ) : (
                <Badge tone="positive">Connected</Badge>
              )
            ) : available ? (
              <Badge>Not connected</Badge>
            ) : (
              <Badge>Not configured</Badge>
            )}
          </div>
          <span className="text-[12px] text-muted">
            {connection
              ? [connection.display_name, detail].filter(Boolean).join(" · ")
              : available
                ? DESCRIPTION[channel]
                : UNAVAILABLE[channel]}
          </span>
          {connection?.last_error && (
            <span className="text-[12px] text-negative">{connection.last_error}</span>
          )}
        </div>
        {available && actions && <div className="flex shrink-0 gap-2">{actions}</div>}
      </div>
      {children}
    </li>
  );
}

function WhatsAppForm({
  orgId,
  connection,
  onSaved,
}: {
  orgId: string;
  connection: Connection | undefined;
  onSaved: () => Promise<void>;
}) {
  const [open, setOpen] = useState(!connection);
  const [phoneNumberId, setPhoneNumberId] = useState(connection?.account ?? "");
  const [token, setToken] = useState("");
  const [template, setTemplate] = useState(connection?.settings.template_name ?? "");
  const [language, setLanguage] = useState(connection?.settings.template_language ?? "en");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  if (!open) {
    return (
      <button
        type="button"
        className="self-start text-[12px] text-accent underline underline-offset-4"
        onClick={() => setOpen(true)}
      >
        Change number, token or template
      </button>
    );
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      await channelsApi.connectWhatsApp(orgId, {
        phone_number_id: phoneNumberId.trim(),
        ...(token.trim() && { access_token: token.trim() }),
        template_name: template.trim(),
        template_language: language.trim() || "en",
      });
      setToken("");
      setOpen(false);
      await onSaved();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  return (
    <form
      onSubmit={(e) => void submit(e)}
      className="flex flex-col gap-4 border-l-2 border-line pl-4"
    >
      <ApiErrorAlert error={error} />
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Phone number ID" htmlFor="wa-phone" hint="WhatsApp Manager → API setup">
          <Input
            id="wa-phone"
            inputMode="numeric"
            required
            value={phoneNumberId}
            onChange={(e) => setPhoneNumberId(e.target.value)}
          />
        </Field>
        <Field
          label="Access token"
          htmlFor="wa-token"
          hint={connection ? "Leave empty to keep the stored token" : "A system user token"}
        >
          <Input
            id="wa-token"
            type="password"
            autoComplete="off"
            required={!connection}
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
        </Field>
        <Field
          label="Approval template"
          htmlFor="wa-template"
          hint="Optional. Lets Datadensity office ask approvers outside WhatsApp's 24-hour window"
        >
          <Input
            id="wa-template"
            placeholder="approval_request"
            value={template}
            onChange={(e) => setTemplate(e.target.value)}
          />
        </Field>
        <Field label="Template language" htmlFor="wa-language" hint="As approved, e.g. en or en_US">
          <Input id="wa-language" value={language} onChange={(e) => setLanguage(e.target.value)} />
        </Field>
      </div>
      <div className="flex gap-2">
        <Button type="submit" disabled={pending}>
          {pending ? "Checking with Meta…" : connection ? "Save" : "Connect WhatsApp"}
        </Button>
        {connection && (
          <Button variant="secondary" disabled={pending} onClick={() => setOpen(false)}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

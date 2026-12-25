"use client";

import { useState, type FormEvent } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { Panel } from "@/components/ui/panel";
import { channelsApi } from "@/lib/api/channels";
import { useResource } from "@/lib/use-resource";

/**
 * The member's own addresses on the channels: Datadensity office takes instructions
 * only from addresses linked to a member. Slack links itself by email;
 * a WhatsApp number is added here.
 */
export function MyChannelsPanel() {
  const org = useOrganization();
  const overview = useResource(() => channelsApi.overview(org.id), `${org.id}:mine`);
  const [number, setNumber] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const data = overview.data;
  if (!data) return null;
  const connected = new Set(data.connections.map((c) => c.channel));
  if (!connected.has("WHATSAPP") && !connected.has("SLACK")) return null;
  const whatsapp = data.mine.find((i) => i.channel === "WHATSAPP");
  const slack = data.mine.find((i) => i.channel === "SLACK");

  async function run(write: () => Promise<unknown>) {
    setPending(true);
    setError(null);
    try {
      await write();
      setNumber("");
      await overview.reload();
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  function link(e: FormEvent) {
    e.preventDefault();
    void run(() => channelsApi.linkWhatsApp(org.id, number));
  }

  return (
    <Panel title="Your channels">
      <div className="flex flex-col gap-5 text-[13px]">
        <ApiErrorAlert error={error} />
        {connected.has("SLACK") && (
          <div className="flex flex-col gap-1">
            <span className="text-fg">Slack</span>
            <span className="text-[12px] text-muted">
              {slack
                ? "Linked. Message the Datadensity office app, or mention it in a channel."
                : "Links itself the first time you message the Datadensity office app, by your email."}
            </span>
          </div>
        )}
        {connected.has("WHATSAPP") && (
          <div className="flex flex-col gap-3">
            <span className="text-fg">WhatsApp</span>
            {whatsapp ? (
              <div className="flex items-center justify-between gap-3">
                <span className="tabular-nums text-muted">+{whatsapp.address}</span>
                <Button
                  variant="secondary"
                  disabled={pending}
                  onClick={() => void run(() => channelsApi.unlink(org.id, "WHATSAPP"))}
                >
                  Remove
                </Button>
              </div>
            ) : (
              <form onSubmit={link} className="flex flex-col gap-3">
                <Field
                  label="Your number"
                  htmlFor="my-whatsapp"
                  hint="With country code. Messages from it count as yours."
                >
                  <Input
                    id="my-whatsapp"
                    type="tel"
                    placeholder="+91 98765 43210"
                    required
                    value={number}
                    onChange={(e) => setNumber(e.target.value)}
                  />
                </Field>
                <Button type="submit" variant="secondary" disabled={pending}>
                  Link number
                </Button>
              </form>
            )}
          </div>
        )}
      </div>
    </Panel>
  );
}

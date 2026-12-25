"use client";

import { useCallback, useEffect, useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonClass } from "@/components/ui/button";
import {
  disconnectGoogle,
  getGoogleConnection,
  googleConnectUrl,
  type GoogleConnection,
} from "@/lib/api/integrations";
import { formatDate } from "@/lib/locale";
import { oauthErrorMessage } from "@/lib/oauth-errors";

interface GoogleConnectionCardProps {
  /** Frontend path Google should send the user back to. */
  returnTo: string;
  /** `?error=` code from a failed connect attempt, if any. */
  errorCode?: string | null;
  onChange?: (connection: GoogleConnection) => void;
}

/** Status of the user's Google Drive / Sheets grant, with connect and disconnect. */
export function GoogleConnectionCard({ returnTo, errorCode, onChange }: GoogleConnectionCardProps) {
  const [connection, setConnection] = useState<GoogleConnection | null>(null);
  const [error, setError] = useState<string | null>(oauthErrorMessage(errorCode ?? null));
  const [pending, setPending] = useState(false);

  const load = useCallback(async () => {
    try {
      const c = await getGoogleConnection();
      setConnection(c);
      onChange?.(c);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the Google connection.");
    }
  }, [onChange]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  async function handleDisconnect() {
    if (!confirm("Disconnect Google Drive? Datadensity office will lose access to your spreadsheet."))
      return;
    setPending(true);
    try {
      await disconnectGoogle();
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not disconnect.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex flex-col gap-5">
      {error && <Alert tone="negative">{error}</Alert>}

      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <div className="flex items-center gap-3">
            <span className="text-fg">Google Drive &amp; Sheets</span>
            {connection &&
              (connection.connected ? (
                <Badge tone="positive">Connected</Badge>
              ) : (
                <Badge>Not connected</Badge>
              ))}
          </div>
          <span className="text-[12px] text-muted">
            {connection?.connected && connection.google_email
              ? `${connection.google_email}${connection.connected_at ? ` · since ${formatDate(connection.connected_at)}` : ""}`
              : "Stores your finance records in a spreadsheet you own."}
          </span>
        </div>

        {connection &&
          (connection.connected ? (
            <Button variant="secondary" onClick={() => void handleDisconnect()} disabled={pending}>
              Disconnect
            </Button>
          ) : (
            <a href={googleConnectUrl(returnTo)} className={buttonClass("primary")}>
              Connect Google Drive
            </a>
          ))}
      </div>

      <p className="border-t border-line pt-4 text-[12px] leading-relaxed text-faint">
        Datadensity office can only see files it creates: its own spreadsheet and document folder. It
        cannot read anything else in your Drive.
      </p>
    </div>
  );
}

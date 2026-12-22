import { apiFetch, apiUrl } from "./client";

export interface GoogleConnection {
  connected: boolean;
  google_email: string | null;
  scopes: string[];
  connected_at: string | null;
}

export const getGoogleConnection = () => apiFetch<GoogleConnection>("/integrations/google");

export const disconnectGoogle = () => apiFetch<null>("/integrations/google", { method: "DELETE" });

/** Browser navigation target that starts the Drive/Sheets grant. */
export const googleConnectUrl = (next = "/integrations") =>
  apiUrl("/integrations/google/connect", { next });

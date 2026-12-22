import { apiFetch, apiUrl } from "./client";
import type { Organization } from "./organizations";

export interface User {
  id: string;
  email: string;
  name: string | null;
  picture_url: string | null;
}

export interface Me {
  user: User;
  organizations: Organization[];
}

export const getMe = () => apiFetch<Me>("/auth/me");

export const logout = () => apiFetch<null>("/auth/logout", { method: "POST" });

/** Browser navigation target that starts Google sign-in. */
export const googleLoginUrl = (next = "/dashboard") => apiUrl("/auth/google/login", { next });

/** A signed-in browser of yours (backend /auth/sessions). */
export interface SignedInSession {
  id: string;
  created_at: string;
  last_seen_at: string | null;
  expires_at: string;
  device: string;
  current: boolean;
}

export const sessionsApi = {
  list: () => apiFetch<SignedInSession[]>("/auth/sessions"),
  end: (id: string) => apiFetch<null>(`/auth/sessions/${id}`, { method: "DELETE" }),
  endOthers: () =>
    apiFetch<{ ended: number }>("/auth/sessions/sign-out-others", { method: "POST" }),
};

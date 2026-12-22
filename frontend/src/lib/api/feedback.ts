/** Pilot feedback (backend app/api/routes/feedback.py). */
import { apiFetch } from "./client";

export type FeedbackKind = "PROBLEM" | "AI_MISTAKE" | "IDEA" | "OTHER";

export interface FeedbackInput {
  kind: FeedbackKind;
  message: string;
  /** The app path the person is on; the backend drops any query string. */
  page?: string;
}

export const feedbackApi = {
  send: (organizationId: string, input: FeedbackInput) =>
    apiFetch<{ id: string; created_at: string }>(`/organizations/${organizationId}/feedback`, {
      method: "POST",
      json: input,
    }),
};

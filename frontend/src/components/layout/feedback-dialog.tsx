"use client";

import { usePathname } from "next/navigation";
import { useId, useRef, useState } from "react";

import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Textarea } from "@/components/ui/field";
import { Segmented } from "@/components/ui/segmented";
import { type FeedbackKind, feedbackApi } from "@/lib/api/feedback";

const KINDS: { value: FeedbackKind; label: string }[] = [
  { value: "PROBLEM", label: "Problem" },
  { value: "AI_MISTAKE", label: "AI got it wrong" },
  { value: "IDEA", label: "Idea" },
  { value: "OTHER", label: "Other" },
];

const PROMPTS: Record<FeedbackKind, string> = {
  PROBLEM: "What happened, and what did you expect?",
  AI_MISTAKE: "Which document or message, and what should it have read?",
  IDEA: "What would make Datadensity office more useful?",
  OTHER: "Tell us anything.",
};

/** "Send feedback" in the sidebar: a native modal dialog (Escape closes it). */
export function FeedbackDialog({ organizationId }: { organizationId: string }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const pathname = usePathname();
  const id = useId();
  const [kind, setKind] = useState<FeedbackKind>("PROBLEM");
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<unknown>(null);

  function open() {
    setSent(false);
    setError(null);
    dialog.current?.showModal();
  }

  async function send(event: React.FormEvent) {
    event.preventDefault();
    setSending(true);
    setError(null);
    try {
      await feedbackApi.send(organizationId, { kind, message, page: pathname });
      setSent(true);
      setMessage("");
    } catch (err) {
      setError(err);
    } finally {
      setSending(false);
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={open}
        className="self-start text-[11px] uppercase tracking-[0.16em] text-faint transition-colors hover:text-accent"
      >
        Send feedback
      </button>
      <dialog
        ref={dialog}
        aria-labelledby={`${id}-title`}
        className="m-auto w-[min(32rem,calc(100vw-2rem))] border border-line bg-surface p-0 text-fg backdrop:bg-black/70"
      >
        <form onSubmit={send} className="flex flex-col gap-5 p-6">
          <div className="flex flex-col gap-2">
            <span className="h-px w-6 bg-accent" />
            <h2 id={`${id}-title`} className="text-lg">
              Send feedback
            </h2>
            <p className="text-[13px] text-muted">
              It goes straight to the Datadensity office team, with the page you are on.
            </p>
          </div>
          {sent ? (
            <Alert tone="positive">Thank you. We read every message.</Alert>
          ) : (
            <>
              <Segmented label="Kind of feedback" options={KINDS} value={kind} onChange={setKind} />
              <Field label="Message" htmlFor={`${id}-message`}>
                <Textarea
                  id={`${id}-message`}
                  required
                  minLength={3}
                  maxLength={4000}
                  rows={6}
                  value={message}
                  placeholder={PROMPTS[kind]}
                  onChange={(e) => setMessage(e.target.value)}
                />
              </Field>
              <ApiErrorAlert error={error} />
            </>
          )}
          <div className="flex justify-end gap-3">
            <Button variant="secondary" type="button" onClick={() => dialog.current?.close()}>
              {sent ? "Close" : "Cancel"}
            </Button>
            {!sent && (
              <Button type="submit" disabled={sending || message.trim().length < 3}>
                {sending ? "Sending…" : "Send"}
              </Button>
            )}
          </div>
        </form>
      </dialog>
    </>
  );
}

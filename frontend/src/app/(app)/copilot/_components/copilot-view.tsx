"use client";

import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/field";
import { copilotApi, MAX_MESSAGE, type CopilotReply, type Turn } from "@/lib/api/copilot";
import { useSpeechInput, type SpeechLanguage } from "@/lib/use-speech-input";
import { DraftCard } from "@/components/copilot/draft-card";
import { ResultView } from "./result-view";
import { VoiceControls } from "./voice-controls";

const VOICE_LANGUAGE_KEY = "ledgerpilot.voice-language";

const EXAMPLES = [
  "Create an invoice for ABC Technologies for ₹25,000 for software development services, due in 15 days.",
  "Record an expense of 4,999 for AWS hosting, paid today.",
  "Which invoices are overdue?",
  "How much do we owe vendors?",
  "What did we spend this month?",
  "Find the invoices over ₹2,50,000 in my email.",
  "Which customers have outstanding invoices?",
];

type Entry =
  | { id: string; role: "user"; text: string }
  | { id: string; role: "assistant"; reply: CopilotReply }
  | { id: string; role: "error"; error: unknown };

/** What the model is shown of the conversation: the words, not the drafts or tables. */
function historyOf(entries: Entry[]): Turn[] {
  return entries.flatMap((e): Turn[] =>
    e.role === "user"
      ? [{ role: "user", text: e.text }]
      : e.role === "assistant"
        ? [{ role: "assistant", text: e.reply.reply.slice(0, 4000) }]
        : [],
  );
}

export function CopilotView() {
  const org = useOrganization();
  const [entries, setEntries] = useState<Entry[]>([]);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const [language, setLanguage] = useState<SpeechLanguage>("en-IN");
  useEffect(() => {
    if (localStorage.getItem(VOICE_LANGUAGE_KEY) === "hi-IN") setLanguage("hi-IN");
  }, []);
  const chooseLanguage = (next: SpeechLanguage) => {
    setLanguage(next);
    localStorage.setItem(VOICE_LANGUAGE_KEY, next);
  };
  const voice = useSpeechInput({ value: message, onChange: setMessage, language });

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [entries, pending]);

  async function send(text: string) {
    const trimmed = text.trim();
    if (!trimmed || pending) return;
    voice.cancel();
    const history = historyOf(entries);
    setEntries((list) => [...list, { id: crypto.randomUUID(), role: "user", text: trimmed }]);
    setMessage("");
    setPending(true);
    try {
      const reply = await copilotApi.ask(org.id, trimmed, history);
      setEntries((list) => [...list, { id: crypto.randomUUID(), role: "assistant", reply }]);
    } catch (error) {
      setEntries((list) => [...list, { id: crypto.randomUUID(), role: "error", error }]);
      setMessage(trimmed); // keep it for a retry
    } finally {
      setPending(false);
      input.current?.focus();
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    void send(message);
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void send(message);
    }
  }

  return (
    <div className="flex max-w-4xl flex-col gap-8">
      {entries.length === 0 ? (
        <section className="flex flex-col gap-4">
          <h2 className="text-[11px] uppercase tracking-[0.18em] text-muted">Try</h2>
          <ul className="grid gap-px border border-line bg-line sm:grid-cols-2">
            {EXAMPLES.map((example) => (
              <li key={example} className="bg-ink">
                <button
                  type="button"
                  onClick={() => void send(example)}
                  className="h-full w-full px-4 py-3 text-left text-[13px] text-muted transition-colors hover:bg-surface hover:text-fg"
                >
                  {example}
                </button>
              </li>
            ))}
          </ul>
          <p className="text-[12px] text-faint">
            Answers come from your records. Drafts are checked against your customers, vendors and
            amounts, and nothing is saved until you confirm it. Then it follows the normal approval
            flow.
          </p>
        </section>
      ) : (
        <ol className="flex flex-col gap-6" aria-live="polite">
          {entries.map((entry) => (
            <li key={entry.id}>
              {entry.role === "user" ? (
                <div className="ml-auto w-fit max-w-[85%] border border-line-strong bg-surface px-4 py-3 text-[14px] text-fg whitespace-pre-wrap">
                  {entry.text}
                </div>
              ) : entry.role === "error" ? (
                <ApiErrorAlert error={entry.error} />
              ) : (
                <div className="flex flex-col gap-4 border-l-2 border-l-accent pl-5">
                  <p className="text-[14px] leading-relaxed text-fg">{entry.reply.reply}</p>
                  {entry.reply.draft && <DraftCard draft={entry.reply.draft} />}
                  {entry.reply.result && <ResultView result={entry.reply.result} />}
                </div>
              )}
            </li>
          ))}
          {pending && (
            <li className="border-l-2 border-l-line-strong pl-5 text-[13px] text-faint">
              Reading your books…
            </li>
          )}
        </ol>
      )}

      <form onSubmit={onSubmit} className="flex flex-col gap-3">
        <Textarea
          ref={input}
          aria-label="Message"
          value={message}
          maxLength={MAX_MESSAGE}
          onChange={(e) => setMessage(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={
            voice.listening
              ? "Listening… speak, then press Stop and check the text"
              : "Describe a transaction, or ask about your books or your email"
          }
          rows={3}
          disabled={pending}
          readOnly={voice.listening}
        />
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <VoiceControls
              listening={voice.listening}
              language={language}
              onLanguage={chooseLanguage}
              onStart={voice.start}
              onStop={voice.stop}
              disabled={pending}
            />
            <span className="text-[12px] text-faint">
              Enter to send · Shift+Enter for a new line
            </span>
          </div>
          <div className="flex items-center gap-3">
            {entries.length > 0 && (
              <Button variant="ghost" onClick={() => setEntries([])} disabled={pending}>
                New conversation
              </Button>
            )}
            <Button type="submit" disabled={pending || !message.trim()}>
              {pending ? "Thinking…" : "Send"}
            </Button>
          </div>
        </div>
        {voice.error && (
          <p role="alert" className="text-[12px] text-negative">
            {voice.error}
          </p>
        )}
      </form>
      <div ref={end} />
    </div>
  );
}

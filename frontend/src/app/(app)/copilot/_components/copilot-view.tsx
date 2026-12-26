"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import { ApiErrorAlert } from "@/components/finance/api-error-alert";
import { useOrganization } from "@/components/session/session-provider";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/field";
import { ApiError } from "@/lib/api/client";
import {
  copilotApi,
  MAX_MESSAGE,
  type Chat,
  type ChatSummary,
  type CopilotReply,
  type SavedDraft,
} from "@/lib/api/copilot";
import { errorCode } from "@/lib/api/errors";
import { useSpeechInput, type SpeechLanguage } from "@/lib/use-speech-input";
import { DraftCard } from "@/components/copilot/draft-card";
import { ChatHistory } from "./chat-history";
import { ResultView } from "./result-view";
import { VoiceControls } from "./voice-controls";

const VOICE_LANGUAGE_KEY = "ledgerpilot.voice-language";
/** The chat that was open, per organisation: reopened on coming back to the page. */
const lastChatKey = (orgId: string) => `datadensity.copilot-chat.${orgId}`;
/** How often a reopened chat checks for a reply asked for before leaving the page. */
const POLL_MS = 3000;

const EXAMPLES = [
  "Create an invoice for ABC Technologies for ₹25,000 for software development services, due in 15 days.",
  "Record an expense of 4,999 for AWS hosting, paid today.",
  "Which invoices are overdue?",
  "How much do we owe vendors?",
  "What did we spend this month?",
  "Find the invoices over ₹2,50,000 in my email.",
  "What was said about the office lease on Slack or WhatsApp?",
];

type Entry =
  | { id: string; role: "user"; text: string }
  | {
      id: string;
      role: "assistant";
      reply: CopilotReply;
      messageId: string | null;
      saved: SavedDraft | null;
    }
  | { id: string; role: "error"; error: unknown };

function entriesOf(chat: Chat): Entry[] {
  return chat.messages.map((m): Entry => {
    if (m.role === "user") return { id: m.id, role: "user", text: m.text };
    if (m.role === "error") {
      const code = m.error_code ?? "internal_error";
      const body = { code, message: m.text, details: {}, request_id: null };
      return { id: m.id, role: "error", error: new ApiError(500, body) };
    }
    const reply = m.reply ?? {
      intent: "unclear",
      reply: m.text,
      draft: null,
      result: null,
      chat_id: chat.id,
      message_id: m.id,
    };
    return { id: m.id, role: "assistant", reply, messageId: m.id, saved: m.saved };
  });
}

/** The chat an error response says the message was kept in (a first message that failed). */
function chatOfError(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  const id = error.body.details?.chat_id;
  return typeof id === "string" ? id : null;
}

/** Shows a chat in the address bar, so a reload or a shared tab opens it again. */
function showInAddress(chatId: string | null) {
  const url = chatId ? `?chat=${encodeURIComponent(chatId)}` : window.location.pathname;
  window.history.replaceState(window.history.state, "", url);
}

export function CopilotView() {
  const org = useOrganization();
  const [chats, setChats] = useState<ChatSummary[] | null>(null);
  const [chatId, setChatId] = useState<string | null>(null);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [opening, setOpening] = useState(true);
  const [openError, setOpenError] = useState<unknown>(null);
  /** This page's own request is being answered. */
  const [pending, setPending] = useState(false);
  /** The chat's last question is being answered by a request from before (the page was left). */
  const [waiting, setWaiting] = useState(false);
  const [message, setMessage] = useState("");
  /** Changes whenever another chat is shown: a late reply for the one before is not shown here. */
  const view = useRef(0);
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

  const refreshChats = useCallback(async () => {
    try {
      setChats(await copilotApi.chats(org.id));
    } catch {
      setChats((list) => list ?? []);
    }
  }, [org.id]);

  const select = useCallback(
    (id: string | null) => {
      setChatId(id);
      if (id) localStorage.setItem(lastChatKey(org.id), id);
      else localStorage.removeItem(lastChatKey(org.id));
      showInAddress(id);
    },
    [org.id],
  );

  const show = useCallback((chat: Chat) => {
    setEntries(entriesOf(chat));
    setWaiting(chat.waiting);
  }, []);

  const open = useCallback(
    async (id: string) => {
      const current = ++view.current;
      voice.cancel();
      select(id);
      setOpening(true);
      setOpenError(null);
      setEntries([]);
      setWaiting(false);
      try {
        const chat = await copilotApi.chat(org.id, id);
        if (view.current === current) show(chat);
      } catch (error) {
        if (view.current !== current) return;
        if (errorCode(error) === "not_found") select(null); // deleted, or another person's
        else setOpenError(error);
      } finally {
        if (view.current === current) setOpening(false);
      }
    },
    // voice.cancel is stable enough for this; listing voice would reopen on every keystroke
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [org.id, select, show],
  );

  function newChat() {
    view.current++;
    voice.cancel();
    select(null);
    setEntries([]);
    setWaiting(false);
    setOpenError(null);
    setOpening(false);
    setMessage("");
    input.current?.focus();
  }

  // Coming back to the page reopens the chat in the address, else the last one.
  useEffect(() => {
    void refreshChats();
    const asked = new URLSearchParams(window.location.search).get("chat");
    const last = asked ?? localStorage.getItem(lastChatKey(org.id));
    if (last) void open(last);
    else setOpening(false);
  }, [org.id, open, refreshChats]);

  // A question asked before leaving the page: check until its reply is kept.
  useEffect(() => {
    if (!waiting || !chatId || pending) return;
    const current = view.current;
    const timer = window.setInterval(async () => {
      try {
        const chat = await copilotApi.chat(org.id, chatId);
        if (view.current !== current || chat.waiting) return;
        show(chat);
        void refreshChats();
      } catch {
        // try again on the next tick
      }
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [waiting, chatId, pending, org.id, show, refreshChats]);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [entries, pending, waiting]);

  async function send(text: string) {
    const trimmed = text.trim();
    if (!trimmed || pending || waiting) return;
    voice.cancel();
    const current = view.current;
    setEntries((list) => [...list, { id: crypto.randomUUID(), role: "user", text: trimmed }]);
    setMessage("");
    setPending(true);
    try {
      const reply = await copilotApi.ask(org.id, trimmed, chatId);
      if (view.current === current) {
        if (reply.chat_id && reply.chat_id !== chatId) select(reply.chat_id);
        setEntries((list) => [
          ...list,
          {
            id: reply.message_id ?? crypto.randomUUID(),
            role: "assistant",
            reply,
            messageId: reply.message_id,
            saved: null,
          },
        ]);
      }
    } catch (error) {
      if (view.current === current) {
        const started = chatOfError(error);
        if (started && started !== chatId) select(started);
        setEntries((list) => [...list, { id: crypto.randomUUID(), role: "error", error }]);
        setMessage(trimmed); // keep it for a retry
      }
    } finally {
      if (view.current === current) {
        setPending(false);
        input.current?.focus();
      }
      void refreshChats();
    }
  }

  async function remove(chat: ChatSummary) {
    if (!confirm(`Delete the chat "${chat.title}"? This can't be undone.`)) return;
    try {
      await copilotApi.deleteChat(org.id, chat.id);
    } catch (error) {
      if (errorCode(error) !== "not_found") {
        setOpenError(error);
        return;
      }
    }
    if (chat.id === chatId) newChat();
    setChats((list) => (list ?? []).filter((c) => c.id !== chat.id));
  }

  function remember(messageId: string | null, saved: SavedDraft) {
    if (!chatId || !messageId) return;
    setEntries((list) =>
      list.map((e) => (e.role === "assistant" && e.messageId === messageId ? { ...e, saved } : e)),
    );
    void copilotApi.rememberSaved(org.id, chatId, messageId, saved).catch(() => {
      // The record is saved either way; only the chat's note of it is lost.
    });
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

  const busy = pending || waiting;

  return (
    <div className="grid max-w-6xl gap-10 lg:grid-cols-[15rem_minmax(0,1fr)]">
      <ChatHistory
        chats={chats}
        activeId={chatId}
        onOpen={(id) => void open(id)}
        onNew={newChat}
        onDelete={(chat) => void remove(chat)}
        disabled={pending}
      />
      <div className="flex min-w-0 max-w-4xl flex-col gap-8">
        <ApiErrorAlert error={openError} />
        {opening ? (
          <p className="text-[13px] text-faint">Opening the chat…</p>
        ) : entries.length === 0 ? (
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
          <ol className="flex flex-col gap-6" aria-live="polite" aria-label="Conversation">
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
                    {entry.reply.draft && (
                      <DraftCard
                        draft={entry.reply.draft}
                        saved={entry.saved}
                        onRemember={(saved) => remember(entry.messageId, saved)}
                      />
                    )}
                    {entry.reply.result && <ResultView result={entry.reply.result} />}
                  </div>
                )}
              </li>
            ))}
            {busy && (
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
                : "Describe a transaction, or ask about your books, emails, chats and documents"
            }
            rows={3}
            disabled={busy || opening}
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
                disabled={busy || opening}
              />
              <span className="text-[12px] text-faint">
                Enter to send · Shift+Enter for a new line
              </span>
            </div>
            <div className="flex items-center gap-3">
              <Button type="submit" disabled={busy || opening || !message.trim()}>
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
    </div>
  );
}

"use client";

import { Button } from "@/components/ui/button";
import type { ChatSummary } from "@/lib/api/copilot";
import { cn } from "@/lib/cn";
import { formatRelative } from "@/lib/locale";

interface ChatHistoryProps {
  chats: ChatSummary[] | null;
  activeId: string | null;
  onOpen: (id: string) => void;
  onNew: () => void;
  onDelete: (chat: ChatSummary) => void;
  disabled?: boolean;
}

/** The person's own copilot chats, newest first (D-057). */
export function ChatHistory({ chats, activeId, onOpen, onNew, onDelete, disabled }: ChatHistoryProps) {
  return (
    <aside className="flex flex-col gap-4">
      <Button variant="secondary" onClick={onNew} disabled={disabled}>
        New chat
      </Button>
      <h2 className="text-[11px] uppercase tracking-[0.18em] text-muted">History</h2>
      {chats === null ? (
        <p className="text-[12px] text-faint">Loading…</p>
      ) : chats.length === 0 ? (
        <p className="text-[12px] text-faint">Your chats are kept here. Only you can see them.</p>
      ) : (
        <nav aria-label="Chat history" className="max-h-56 overflow-y-auto lg:max-h-[70vh]">
          <ul className="flex flex-col border-t border-line">
            {chats.map((chat) => {
              const active = chat.id === activeId;
              return (
                <li key={chat.id} className="group relative border-b border-line">
                  <button
                    type="button"
                    onClick={() => onOpen(chat.id)}
                    disabled={disabled}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "flex w-full flex-col gap-0.5 border-l-2 py-2.5 pl-3 pr-8 text-left transition-colors disabled:cursor-not-allowed",
                      active
                        ? "border-l-accent bg-surface text-fg"
                        : "border-l-transparent text-muted hover:bg-surface hover:text-fg",
                    )}
                  >
                    <span className="truncate text-[13px]">{chat.title}</span>
                    <span className="text-[11px] text-faint">{formatRelative(chat.updated_at)}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onDelete(chat)}
                    disabled={disabled}
                    aria-label={`Delete chat: ${chat.title}`}
                    title="Delete chat"
                    className="absolute right-1 top-2 px-2 py-1 text-[13px] text-faint opacity-0 transition-opacity hover:text-negative focus:opacity-100 group-hover:opacity-100 disabled:hidden"
                  >
                    ×
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>
      )}
    </aside>
  );
}

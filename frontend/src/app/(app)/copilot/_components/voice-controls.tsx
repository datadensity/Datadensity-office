"use client";

import { cn } from "@/lib/cn";
import type { SpeechLanguage } from "@/lib/use-speech-input";

const LANGUAGES: readonly { value: SpeechLanguage; label: string; name: string }[] = [
  { value: "en-IN", label: "EN", name: "English" },
  { value: "hi-IN", label: "हिं", name: "Hindi" },
];

interface VoiceControlsProps {
  listening: boolean;
  language: SpeechLanguage;
  onLanguage: (language: SpeechLanguage) => void;
  onStart: () => void;
  onStop: () => void;
  disabled?: boolean;
}

/**
 * Speak instead of type. The browser turns speech into text (D-046); the
 * text lands in the message box for review and is never sent on its own.
 */
export function VoiceControls({
  listening,
  language,
  onLanguage,
  onStart,
  onStop,
  disabled,
}: VoiceControlsProps) {
  return (
    <div className="flex items-center border border-line">
      <button
        type="button"
        onClick={listening ? onStop : onStart}
        disabled={disabled}
        aria-pressed={listening}
        title={listening ? "Stop listening" : "Speak your request"}
        className={cn(
          "flex h-9 items-center gap-2 border-r border-line px-3 text-[12px] transition-colors",
          "disabled:cursor-not-allowed disabled:opacity-40",
          listening ? "bg-accent text-ink" : "text-muted hover:text-fg",
        )}
      >
        <MicIcon />
        {listening ? (
          <>
            <span className="size-1.5 animate-pulse bg-ink" aria-hidden />
            Stop
          </>
        ) : (
          "Speak"
        )}
      </button>
      <div role="radiogroup" aria-label="Speech language" className="flex">
        {LANGUAGES.map((l) => (
          <button
            key={l.value}
            type="button"
            role="radio"
            aria-checked={l.value === language}
            aria-label={l.name}
            title={l.name}
            disabled={listening || disabled}
            onClick={() => onLanguage(l.value)}
            className={cn(
              "h-9 min-w-9 px-2 text-[12px] transition-colors disabled:cursor-not-allowed",
              l.value === language
                ? "bg-raised text-fg shadow-[inset_0_-2px_0_var(--color-accent)]"
                : "text-muted hover:text-fg disabled:opacity-40",
            )}
          >
            {l.label}
          </button>
        ))}
      </div>
    </div>
  );
}

function MicIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden>
      <rect x="5.5" y="1.5" width="5" height="8" />
      <path d="M3 7.5a5 5 0 0 0 10 0M8 12.5v2.5M5.5 15h5" strokeLinecap="square" />
    </svg>
  );
}

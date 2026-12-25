"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

/**
 * Voice typing with the browser's own speech recognition (Web Speech API, D-046).
 * No model of ours is called: the browser turns speech into text (Chrome and
 * Edge use their vendor's speech service, Safari recognises on the device).
 * Firefox and Brave have none, so `supported` is false there and `start`
 * explains which browsers to use.
 */

export type SpeechLanguage = "en-IN" | "hi-IN";

// The Web Speech API is not in TypeScript's DOM types everywhere; just what we use.
interface RecognitionAlternative {
  transcript: string;
}
interface RecognitionResult {
  readonly isFinal: boolean;
  readonly length: number;
  [index: number]: RecognitionAlternative;
}
interface RecognitionEvent {
  readonly resultIndex: number;
  readonly results: { readonly length: number; [index: number]: RecognitionResult };
}
interface RecognitionErrorEvent {
  readonly error: string;
}
interface Recognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: RecognitionEvent) => void) | null;
  onerror: ((event: RecognitionErrorEvent) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type RecognitionConstructor = new () => Recognition;

function recognitionClass(): RecognitionConstructor | null {
  if (typeof window === "undefined") return null;
  // Brave exposes the API but has no speech service behind it: every attempt fails.
  if ("brave" in navigator) return null;
  const w = window as unknown as {
    SpeechRecognition?: RecognitionConstructor;
    webkitSpeechRecognition?: RecognitionConstructor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

const ERRORS: Record<string, string> = {
  "not-allowed":
    "The microphone is blocked. Allow it from the icon in the browser's address bar.",
  "service-not-allowed":
    "This browser doesn't allow voice typing here. Try Chrome or Edge.",
  "audio-capture": "No microphone was found.",
  network:
    "This browser couldn't reach its speech service. Use Google Chrome, Microsoft Edge or Safari; Brave, Opera and other Chromium browsers don't include it.",
  "no-speech": "Nothing was heard. Try again a little closer to the microphone.",
  "language-not-supported": "This browser can't recognise that language.",
};

const UNSUPPORTED =
  "Voice typing doesn't work in this browser. Open Datadensity office in Google Chrome, Microsoft Edge or Safari to use it.";

/** Joins dictated words onto what was typed before, with one space between. */
function joined(before: string, spoken: string): string {
  const said = spoken.trim();
  if (!said) return before;
  return before && !/\s$/.test(before) ? `${before} ${said}` : `${before}${said}`;
}

interface Options {
  /** The text box's current value, kept: speech is added after it. */
  value: string;
  onChange: (text: string) => void;
  language: SpeechLanguage;
}

const noSubscribe = () => () => {};

export function useSpeechInput({ value, onChange, language }: Options) {
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const recognition = useRef<Recognition | null>(null);
  const latest = useRef({ value, onChange });
  useEffect(() => {
    latest.current = { value, onChange };
  });

  // The server render can't know the browser, so it says "unsupported".
  const supported = useSyncExternalStore(
    noSubscribe,
    () => recognitionClass() !== null,
    () => false,
  );

  useEffect(() => () => recognition.current?.abort(), []);

  /** Stops listening; words still being recognised are added. */
  const stop = useCallback(() => recognition.current?.stop(), []);
  /** Stops listening and drops anything not yet added (e.g. on send). */
  const cancel = useCallback(() => {
    const r = recognition.current;
    if (!r) return;
    r.onresult = null;
    r.abort();
  }, []);

  const start = useCallback(() => {
    const Klass = recognitionClass();
    if (!Klass) {
      setError(UNSUPPORTED);
      return;
    }
    if (recognition.current) return;
    const r = new Klass();
    r.lang = language;
    r.continuous = true; // keep listening through pauses until stopped
    r.interimResults = true; // show words as they are recognised
    const before = latest.current.value;
    let final = "";

    r.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i];
        if (result.isFinal) final += `${result[0].transcript} `;
        else interim += result[0].transcript;
      }
      latest.current.onChange(joined(before, final + interim));
    };
    r.onerror = (event) => {
      if (event.error !== "aborted") setError(ERRORS[event.error] ?? "Voice typing stopped.");
    };
    r.onend = () => {
      recognition.current = null;
      setListening(false);
    };

    setError(null);
    recognition.current = r;
    try {
      r.start();
      setListening(true);
    } catch {
      recognition.current = null;
      setError("Voice typing couldn't start. Try again.");
    }
  }, [language]);

  return { supported, listening, error, start, stop, cancel };
}

"use client";

import { Field, Input } from "@/components/ui/field";

/** Same rule as the backend (app/hr/rules.py): 6 digits, not 111111, not 123456. */
export function pinProblem(pin: string): string | null {
  if (!/^\d{6}$/.test(pin)) return "The PIN must be exactly 6 digits.";
  if (/^(\d)\1{5}$/.test(pin)) return "Choose a PIN that isn't one digit repeated.";
  if ("0123456789".includes(pin) || "9876543210".includes(pin))
    return "Choose a PIN that isn't a run like 123456.";
  return null;
}

/** New PIN typed twice. */
export function NewPinFields({
  pin,
  again,
  onPin,
  onAgain,
  serverError,
}: {
  pin: string;
  again: string;
  onPin: (v: string) => void;
  onAgain: (v: string) => void;
  serverError?: string;
}) {
  const problem = pin.length === 6 ? pinProblem(pin) : null;
  const mismatch = again.length > 0 && again !== pin;
  const digits = (set: (v: string) => void) => (e: { target: { value: string } }) =>
    set(e.target.value.replace(/\D/g, "").slice(0, 6));
  return (
    <>
      <Field
        label="New PIN"
        htmlFor="pin-new"
        hint="6 digits. Not a repeat like 111111 or a run like 123456."
        error={problem ?? serverError}
      >
        <Input
          id="pin-new"
          type="password"
          inputMode="numeric"
          autoComplete="new-password"
          value={pin}
          onChange={digits(onPin)}
          required
        />
      </Field>
      <Field
        label="New PIN again"
        htmlFor="pin-again"
        error={mismatch ? "The PINs don't match" : undefined}
      >
        <Input
          id="pin-again"
          type="password"
          inputMode="numeric"
          autoComplete="new-password"
          value={again}
          onChange={digits(onAgain)}
          required
        />
      </Field>
    </>
  );
}

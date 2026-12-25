"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { hrFieldErrors } from "@/lib/api/hr";
import { portalApi } from "@/lib/api/portal";
import { NewPinFields, pinProblem } from "./pin-fields";
import { PortalProblem } from "./portal-problem";

export function ChangePin() {
  const [current, setCurrent] = useState("");
  const [pin, setPin] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const fields = hrFieldErrors(error);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      await portalApi.changePin(current, pin);
      setDone(true);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
      setCurrent("");
    }
  }

  return (
    <div className="flex max-w-sm flex-col gap-8">
      <div className="flex flex-col gap-3">
        <Link href="/portal" className="text-[12px] text-muted hover:text-fg">
          ← Back
        </Link>
        <h1 className="text-2xl text-fg">Change PIN</h1>
      </div>
      {done ? (
        <Alert tone="positive">
          Your PIN is changed. Any other phone or computer signed in as you has been signed out.
        </Alert>
      ) : (
        <form onSubmit={submit} className="flex flex-col gap-5">
          {Object.keys(fields).length === 0 && <PortalProblem error={error} />}
          <Field label="Current PIN" htmlFor="pin-current" error={fields.current_pin}>
            <Input
              id="pin-current"
              type="password"
              inputMode="numeric"
              autoComplete="current-password"
              value={current}
              onChange={(e) => setCurrent(e.target.value.replace(/\D/g, ""))}
              maxLength={12}
              required
            />
          </Field>
          <NewPinFields
            pin={pin}
            again={again}
            onPin={setPin}
            onAgain={setAgain}
            serverError={fields.new_pin}
          />
          <Button
            type="submit"
            disabled={pending || !current || pinProblem(pin) !== null || pin !== again}
          >
            {pending ? "Saving…" : "Change PIN"}
          </Button>
        </form>
      )}
    </div>
  );
}

"use client";

import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Field, Input } from "@/components/ui/field";
import { portalApi } from "@/lib/api/portal";
import { PortalProblem } from "./portal-problem";

/** Employee code (from the ID card) and the 6-digit PIN chosen when joining. */
export function PortalSignIn({ onSignedIn }: { onSignedIn: () => void }) {
  const [code, setCode] = useState("");
  const [pin, setPin] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      await portalApi.signIn(code.trim(), pin);
      setPin("");
      onSignedIn();
    } catch (err) {
      setError(err);
      setPin("");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="mx-auto flex w-full max-w-sm flex-col gap-8 pt-6 md:pt-14">
      <div className="flex flex-col gap-3">
        <span className="h-px w-8 bg-accent" aria-hidden />
        <h1 className="text-2xl text-fg">Employee portal</h1>
        <p className="text-[14px] leading-relaxed text-muted">
          Sign in with the employee code on your ID card and the PIN you chose when you joined.
        </p>
      </div>
      <form onSubmit={submit} className="flex flex-col gap-5">
        <PortalProblem error={error} />
        <Field label="Employee code" htmlFor="p-code" hint="As printed on your ID card, like ABC-0001">
          <Input
            id="p-code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            autoComplete="username"
            autoCapitalize="characters"
            spellCheck={false}
            maxLength={20}
            required
          />
        </Field>
        <Field label="PIN" htmlFor="p-pin">
          <Input
            id="p-pin"
            type="password"
            inputMode="numeric"
            autoComplete="current-password"
            value={pin}
            onChange={(e) => setPin(e.target.value.replace(/\D/g, ""))}
            maxLength={12}
            required
          />
        </Field>
        <Button type="submit" disabled={pending || !code.trim() || !pin}>
          {pending ? "Signing in…" : "Sign in"}
        </Button>
      </form>
      <p className="text-[12px] leading-relaxed text-faint">
        Forgot your PIN? Ask HR for a PIN reset link.
      </p>
    </div>
  );
}

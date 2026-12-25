"use client";

import Link from "next/link";
import { useState, type FormEvent, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Loading } from "@/components/ui/loading";
import { errorCode } from "@/lib/api/errors";
import { hrFieldErrors } from "@/lib/api/hr";
import { portalApi } from "@/lib/api/portal";
import { useResource } from "@/lib/use-resource";
import { NewPinFields, pinProblem } from "./pin-fields";
import { PortalProblem } from "./portal-problem";

/** Opened from the one-time link HR sends when an employee forgets their PIN. */
export function ResetPin({ token }: { token: string }) {
  const info = useResource(() => portalApi.resetInfo(token), `pin-reset:${token}`);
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
      await portalApi.resetPin(token, pin);
      setDone(true);
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  }

  if (info.error || errorCode(error) === "invalid_link") {
    const network = errorCode(info.error) === "network_error";
    return (
      <Message title={network ? "Can’t reach the server" : "This link can’t be used"}>
        {network
          ? "Check your internet connection and open the link again."
          : "It may have expired (links work for 24 hours), already been used, or been replaced by a newer one. Ask HR for a new PIN reset link."}
      </Message>
    );
  }
  if (!info.data) return <Loading />;
  if (done) {
    return (
      <Message title="Your new PIN is set">
        Sign in to the employee portal with your code {info.data.employee_code} and the new PIN.
        <span className="mt-6 block">
          <Link href="/portal" className="text-accent hover:underline">
            Go to the employee portal →
          </Link>
        </span>
      </Message>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-sm flex-col gap-8 pt-6 md:pt-14">
      <div className="flex flex-col gap-3">
        <span className="text-[11px] uppercase tracking-[0.2em] text-accent">
          {info.data.organization}
        </span>
        <h1 className="text-2xl text-fg">Choose a new PIN</h1>
        <p className="text-[14px] leading-relaxed text-muted">
          For {info.data.name} ({info.data.employee_code}). This also signs you out everywhere
          you were signed in.
        </p>
      </div>
      <form onSubmit={submit} className="flex flex-col gap-5">
        {!fields.pin && <PortalProblem error={error} />}
        <NewPinFields
          pin={pin}
          again={again}
          onPin={setPin}
          onAgain={setAgain}
          serverError={fields.pin}
        />
        <Button type="submit" disabled={pending || pinProblem(pin) !== null || pin !== again}>
          {pending ? "Saving…" : "Set PIN"}
        </Button>
      </form>
    </div>
  );
}

function Message({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mx-auto flex max-w-lg flex-col gap-4 border border-line bg-surface p-8">
      <span className="h-px w-8 bg-accent" aria-hidden />
      <h1 className="text-2xl text-fg">{title}</h1>
      <p className="text-[14px] leading-relaxed text-muted">{children}</p>
    </div>
  );
}

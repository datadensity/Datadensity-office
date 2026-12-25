"use client";

import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/field";
import { Loading } from "@/components/ui/loading";
import { ApiError } from "@/lib/api/client";
import { errorCode } from "@/lib/api/errors";
import {
  BLOOD_GROUPS,
  GENDERS,
  hrFieldErrors,
  joinApi,
  type FileKind,
  type Gender,
  type OnboardingFiles,
  type OnboardingInfo,
} from "@/lib/api/hr";
import { shrinkImage } from "@/lib/images";
import { formatDate, formatDateTime } from "@/lib/locale";
import { useResource } from "@/lib/use-resource";

const MAX_FILE_BYTES = 5 * 1024 * 1024;
const IMAGE = "image/jpeg,image/png";
const IMAGE_OR_PDF = "image/jpeg,image/png,application/pdf";

type Text =
  | "email"
  | "phone"
  | "date_of_birth"
  | "gender"
  | "blood_group"
  | "father_or_spouse_name"
  | "current_address"
  | "permanent_address"
  | "emergency_contact_name"
  | "emergency_contact_relation"
  | "emergency_contact_phone"
  | "pan"
  | "aadhaar_number"
  | "bank_account_name"
  | "bank_account_number"
  | "bank_ifsc"
  | "pin"
  | "pin_again";

const EMPTY = {} as Record<Text, string>;

export function JoinForm({ token }: { token: string }) {
  const info = useResource(() => joinApi.open(token), `join:${token}`);
  const [done, setDone] = useState<{ employee_code: string; email: string } | null>(null);

  if (done) return <Welcome info={info.data} done={done} />;
  if (info.error) return <LinkProblem error={info.error} />;
  if (!info.data) return <Loading />;
  return <Form token={token} info={info.data} reload={info.reload} onDone={setDone} />;
}

function Form({
  token,
  info,
  reload,
  onDone,
}: {
  token: string;
  info: OnboardingInfo;
  reload: () => Promise<void>;
  onDone: (d: { employee_code: string; email: string }) => void;
}) {
  const [values, setValues] = useState<Record<Text, string>>({ ...EMPTY, email: info.email ?? "" });
  const [sameAddress, setSameAddress] = useState(true);
  const [files, setFiles] = useState<OnboardingFiles>({});
  const [fileErrors, setFileErrors] = useState<Partial<Record<FileKind, string>>>({});
  const [read, setRead] = useState(false);
  const [accepted, setAccepted] = useState(false);
  const [consent, setConsent] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [pending, setPending] = useState(false);
  const top = useRef<HTMLDivElement>(null);
  const server = hrFieldErrors(error);
  const pinMismatch = values.pin_again !== "" && values.pin !== values.pin_again;
  // A file checked in the browser replaces the server's message for it; an
  // empty entry must not hide what the server said.
  const errors: Record<string, string | undefined> = { ...server };
  for (const [kind, message] of Object.entries(fileErrors)) if (message) errors[kind] = message;
  if (pinMismatch) errors.pin_again = "The PINs don't match";
  const first = info.name.split(" ")[0];

  const v = (key: Text) => values[key] ?? "";
  const set = (key: Text) => (e: { target: { value: string } }) =>
    setValues((s) => ({ ...s, [key]: e.target.value }));

  const text = (key: Text, label: string, props: Parameters<typeof Input>[0] = {}, hint?: string) => (
    <Field label={label} htmlFor={`j-${key}`} hint={hint} error={errors[key]}>
      <Input id={`j-${key}`} value={v(key)} onChange={set(key)} maxLength={200} {...props} />
    </Field>
  );

  async function pick(kind: FileKind, file: File | undefined) {
    setFileErrors((s) => ({ ...s, [kind]: undefined }));
    if (!file) {
      setFiles((s) => ({ ...s, [kind]: undefined }));
      return;
    }
    const ready = await shrinkImage(file);
    if (ready.size > MAX_FILE_BYTES) {
      setFileErrors((s) => ({ ...s, [kind]: "At most 5 MB. Take a smaller photo or scan." }));
      setFiles((s) => ({ ...s, [kind]: undefined }));
      return;
    }
    setFiles((s) => ({ ...s, [kind]: ready }));
  }

  const missing = (["photo", "aadhaar_front", "pan"] as const).filter((k) => !files[k]);
  const ready =
    accepted &&
    consent &&
    missing.length === 0 &&
    /^\d{6}$/.test(v("pin")) &&
    v("pin") === v("pin_again");

  async function submit(e: FormEvent) {
    e.preventDefault();
    setPending(true);
    setError(null);
    const optional = (key: Text) => v(key).trim() || undefined;
    try {
      onDone(
        await joinApi.submit(
          token,
          {
            email: v("email").trim(),
            phone: v("phone").trim(),
            date_of_birth: v("date_of_birth"),
            gender: v("gender") as Gender,
            blood_group: optional("blood_group"),
            father_or_spouse_name: optional("father_or_spouse_name"),
            current_address: v("current_address").trim(),
            permanent_address: sameAddress ? undefined : optional("permanent_address"),
            emergency_contact_name: v("emergency_contact_name").trim(),
            emergency_contact_relation: v("emergency_contact_relation").trim(),
            emergency_contact_phone: v("emergency_contact_phone").trim(),
            pan: v("pan").trim(),
            aadhaar_number: v("aadhaar_number"),
            bank_account_name: optional("bank_account_name"),
            bank_account_number: optional("bank_account_number"),
            bank_ifsc: optional("bank_ifsc"),
            pin: v("pin"),
            consent,
            accept_policies: accepted,
            policies_version: info.policies_version,
          },
          files,
        ),
      );
    } catch (err) {
      setError(err);
      if (err instanceof ApiError && err.status === 409) {
        // The policies changed while the form was open: show the new text.
        setAccepted(false);
        setRead(false);
        await reload();
      }
      top.current?.scrollIntoView({ behavior: "smooth" });
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-12" noValidate>
      <div ref={top} className="flex flex-col gap-4 border-b border-line pb-8">
        <span className="text-[11px] uppercase tracking-[0.2em] text-accent">{info.organization}</span>
        <h1 className="text-3xl text-fg md:text-4xl">Welcome, {first}</h1>
        <p className="text-[14px] leading-relaxed text-muted">
          You are joining as <span className="text-fg">{info.designation}</span>
          {info.department && <> in {info.department}</>}
          {info.joining_date && <> from {formatDate(info.joining_date)}</>}. Fill in your details
          below; it takes about ten minutes. Keep your PAN card, Aadhaar card and a photo of
          yourself ready.
        </p>
        <p className="text-[12px] text-faint">
          This link works once, until {formatDateTime(info.expires_at)}.
        </p>
      </div>

      <FormProblem error={error} issues={server} />

      <Section n="01" title="About you">
        {text("date_of_birth", "Date of birth", { type: "date", required: true, max: maxBirthDate() })}
        <Field label="Gender" htmlFor="j-gender" error={errors.gender}>
          <Select id="j-gender" value={v("gender")} onChange={set("gender")} required>
            <option value="" disabled>
              Choose
            </option>
            {GENDERS.map((g) => (
              <option key={g.value} value={g.value}>
                {g.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Blood group" htmlFor="j-blood_group" hint="Optional. Printed on your ID card." error={errors.blood_group}>
          <Select id="j-blood_group" value={v("blood_group")} onChange={set("blood_group")}>
            <option value="">Not sure</option>
            {BLOOD_GROUPS.map((b) => (
              <option key={b} value={b}>
                {b}
              </option>
            ))}
          </Select>
        </Field>
        {text("father_or_spouse_name", "Father’s or spouse’s name", {}, "Optional")}
      </Section>

      <Section n="02" title="Contact">
        {text(
          "email",
          "Personal email",
          { type: "email", required: true, autoComplete: "email", inputMode: "email" },
          "Your welcome email, joining letter and ID card go here",
        )}
        {text(
          "phone",
          "Mobile",
          { type: "tel", required: true, autoComplete: "tel", maxLength: 20, inputMode: "tel" },
          "10-digit Indian number",
        )}
        <Wide>
          <Field label="Current address" htmlFor="j-current_address" hint="With PIN code" error={errors.current_address}>
            <Textarea
              id="j-current_address"
              rows={3}
              maxLength={500}
              value={v("current_address")}
              onChange={set("current_address")}
              autoComplete="street-address"
              required
            />
          </Field>
        </Wide>
        <Wide>
          <Check checked={sameAddress} onChange={setSameAddress}>
            My permanent address is the same
          </Check>
        </Wide>
        {!sameAddress && (
          <Wide>
            <Field label="Permanent address" htmlFor="j-permanent_address" error={errors.permanent_address}>
              <Textarea
                id="j-permanent_address"
                rows={3}
                maxLength={500}
                value={v("permanent_address")}
                onChange={set("permanent_address")}
              />
            </Field>
          </Wide>
        )}
      </Section>

      <Section n="03" title="Emergency contact" note="Someone we can call if something happens to you at work.">
        {text("emergency_contact_name", "Name", { required: true })}
        {text("emergency_contact_relation", "Relation", { required: true, maxLength: 100, placeholder: "e.g. Mother" })}
        {text("emergency_contact_phone", "Their mobile", { type: "tel", required: true, maxLength: 20, inputMode: "tel" })}
      </Section>

      <Section
        n="04"
        title="Identity documents"
        note="Your full Aadhaar number is checked and then thrown away: only its last 4 digits are kept. Photos can be JPEG or PNG; the Aadhaar and PAN copies can also be PDFs. At most 5 MB each."
      >
        {text("pan", "PAN", { required: true, maxLength: 10, className: "uppercase", autoCapitalize: "characters", placeholder: "ABCDE1234F" })}
        {text(
          "aadhaar_number",
          "Aadhaar number",
          { required: true, maxLength: 14, inputMode: "numeric", autoComplete: "off", placeholder: "1234 5678 9012" },
          "12 digits",
        )}
        <Upload kind="photo" label="Your photo" accept={IMAGE} hint="A clear, recent face photo for your ID card" files={files} errors={errors} pick={pick} />
        <Upload kind="pan" label="PAN card" accept={IMAGE_OR_PDF} files={files} errors={errors} pick={pick} />
        <Upload kind="aadhaar_front" label="Aadhaar (front)" accept={IMAGE_OR_PDF} files={files} errors={errors} pick={pick} />
        <Upload kind="aadhaar_back" label="Aadhaar (back)" accept={IMAGE_OR_PDF} hint="Optional" files={files} errors={errors} pick={pick} />
      </Section>

      <Section n="05" title="Bank account" note="Optional now. Your salary is paid here; you can also give it to HR later.">
        {text("bank_account_name", "Account holder")}
        {text("bank_account_number", "Account number", { maxLength: 30, inputMode: "numeric", autoComplete: "off" })}
        {text("bank_ifsc", "IFSC", { maxLength: 11, className: "uppercase", autoCapitalize: "characters", placeholder: "HDFC0001234" })}
      </Section>

      <Section
        n="06"
        title="Your portal PIN"
        note="With the employee code on your ID card, this PIN signs you in to the employee portal. Choose 6 digits that are not easy to guess, and never share it."
      >
        {text("pin", "PIN", { type: "password", required: true, maxLength: 6, inputMode: "numeric", autoComplete: "new-password" })}
        {text("pin_again", "PIN again", { type: "password", required: true, maxLength: 6, inputMode: "numeric", autoComplete: "new-password" })}
      </Section>

      <Section n="07" title="Terms and policies" note={`Version ${info.policies_version}`}>
        <Wide>
          <Policies text={info.policies} onRead={() => setRead(true)} />
        </Wide>
        <Wide>
          <div className="flex flex-col gap-4">
            <Check checked={accepted} onChange={setAccepted} disabled={!read}>
              I have read the terms and policies of {info.organization} and I accept them.
              {!read && <span className="text-faint"> Scroll to the end to accept.</span>}
            </Check>
            <Check checked={consent} onChange={setConsent}>
              I agree that {info.organization} keeps the details and documents I give here for my
              employment records, as the Digital Personal Data Protection Act, 2023 allows.
            </Check>
            {errors.form && <p className="text-[12px] text-negative">{errors.form}</p>}
          </div>
        </Wide>
      </Section>

      <div className="flex flex-col gap-3 border-t border-line pt-8">
        <Button type="submit" disabled={pending || !ready} className="h-11 w-full sm:w-auto">
          {pending ? "Sending…" : "Submit my details"}
        </Button>
        {!ready && !pending && (
          <p className="text-[12px] text-faint">
            {missing.length > 0
              ? "Add your photo, PAN card and the front of your Aadhaar card."
              : !/^\d{6}$/.test(v("pin")) || v("pin") !== v("pin_again")
                ? "Choose your 6-digit PIN and enter it twice."
                : "Accept the policies and agree to keep your details to continue."}
          </p>
        )}
      </div>
    </form>
  );
}

function maxBirthDate(): string {
  const d = new Date();
  d.setFullYear(d.getFullYear() - 14);
  return d.toISOString().slice(0, 10);
}

function Section({
  n,
  title,
  note,
  children,
}: {
  n: string;
  title: string;
  note?: string;
  children: ReactNode;
}) {
  return (
    <fieldset className="flex flex-col gap-6">
      <legend className="flex w-full items-baseline gap-3 border-b border-line pb-3">
        <span className="text-[11px] text-accent">{n}</span>
        <span className="text-[12px] uppercase tracking-[0.18em] text-fg">{title}</span>
      </legend>
      {note && <p className="-mt-2 text-[13px] leading-relaxed text-muted">{note}</p>}
      <div className="grid gap-5 sm:grid-cols-2">{children}</div>
    </fieldset>
  );
}

function Wide({ children }: { children: ReactNode }) {
  return <div className="sm:col-span-2">{children}</div>;
}

function Check({
  checked,
  onChange,
  disabled,
  children,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  disabled?: boolean;
  children: ReactNode;
}) {
  return (
    <label className="flex cursor-pointer items-start gap-3 text-[13px] leading-relaxed text-muted has-[:disabled]:cursor-not-allowed">
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 h-4 w-4 shrink-0 appearance-none border border-line-strong bg-ink checked:border-accent checked:bg-accent disabled:opacity-40"
      />
      <span>{children}</span>
    </label>
  );
}

function Upload({
  kind,
  label,
  accept,
  hint,
  files,
  errors,
  pick,
}: {
  kind: FileKind;
  label: string;
  accept: string;
  hint?: string;
  files: OnboardingFiles;
  errors: Record<string, string | undefined>;
  pick: (kind: FileKind, file: File | undefined) => Promise<void>;
}) {
  const file = files[kind];
  return (
    <Field label={label} htmlFor={`j-file-${kind}`} hint={hint} error={errors[kind]}>
      <label
        htmlFor={`j-file-${kind}`}
        className="flex h-10 cursor-pointer items-center justify-between gap-3 border border-dashed border-line-strong bg-ink px-3 text-[13px] transition-colors hover:border-accent"
      >
        <span className={file ? "truncate text-fg" : "text-faint"}>
          {file ? file.name : "Choose a file or take a photo"}
        </span>
        <span className="shrink-0 text-[11px] uppercase tracking-[0.14em] text-accent">
          {file ? "Change" : "Upload"}
        </span>
      </label>
      <input
        id={`j-file-${kind}`}
        type="file"
        accept={accept}
        className="sr-only"
        onChange={(e) => void pick(kind, e.target.files?.[0])}
      />
    </Field>
  );
}

function Policies({ text, onRead }: { text: string; onRead: () => void }) {
  const box = useRef<HTMLDivElement>(null);

  function check() {
    const el = box.current;
    if (el && el.scrollTop + el.clientHeight >= el.scrollHeight - 24) onRead();
  }
  // Short enough to fit without scrolling: it has been seen.
  useEffect(check);

  return (
    <div
      ref={box}
      onScroll={check}
      tabIndex={0}
      aria-label="Terms and policies"
      className="max-h-80 overflow-y-auto whitespace-pre-wrap border border-line bg-ink p-5 text-[13px] leading-relaxed text-muted outline-none focus:border-accent"
    >
      {text}
    </div>
  );
}

// How each field is named in the list of problems at the top of the form.
const LABELS: Record<string, string> = {
  email: "Personal email",
  phone: "Mobile",
  date_of_birth: "Date of birth",
  gender: "Gender",
  blood_group: "Blood group",
  father_or_spouse_name: "Father’s or spouse’s name",
  current_address: "Current address",
  permanent_address: "Permanent address",
  emergency_contact_name: "Emergency contact name",
  emergency_contact_relation: "Emergency contact relation",
  emergency_contact_phone: "Emergency contact mobile",
  pan: "PAN",
  aadhaar_number: "Aadhaar number",
  bank_account_name: "Account holder",
  bank_account_number: "Account number",
  bank_ifsc: "IFSC",
  pin: "PIN",
  photo: "Your photo",
  aadhaar_front: "Aadhaar (front)",
  aadhaar_back: "Aadhaar (back)",
  policies_version: "Terms and policies",
};

function FormProblem({ error, issues }: { error: unknown; issues: Record<string, string> }) {
  if (!error) return null;
  const code = errorCode(error);
  let message = error instanceof Error ? error.message : "Something went wrong.";
  if (error instanceof ApiError && error.status === 409) {
    message =
      "The company updated its policies while you were filling in the form. Read the new version below and accept it again; your other details are kept.";
  } else if (error instanceof ApiError && error.status === 429) {
    message = "Too many tries. Wait a minute and submit again.";
  } else if (code === "network_error") {
    message = "Your connection dropped. Check it and submit again; nothing was lost.";
  } else if (code === "validation_failed" || code === "invalid_request") {
    // List every problem here too, so none can go unseen.
    const list = Object.entries(issues);
    if (list.length > 0) {
      return (
        <Alert tone="negative">
          <span className="text-fg">Please fix {list.length === 1 ? "this" : "these"}:</span>
          <ul className="mt-2 flex list-disc flex-col gap-1 pl-5">
            {list.map(([key, text]) => (
              <li key={key}>
                {key === "form" ? text : `${LABELS[key] ?? key}: ${text}`}
              </li>
            ))}
          </ul>
        </Alert>
      );
    }
    message = error instanceof Error ? error.message : "Some details need attention.";
  }
  return <Alert tone="negative">{message}</Alert>;
}

function LinkProblem({ error }: { error: unknown }) {
  const code = errorCode(error);
  const network = code === "network_error";
  return (
    <div className="flex flex-col gap-4 border border-line bg-surface p-8">
      <span className="h-px w-8 bg-accent" aria-hidden />
      <h1 className="text-2xl text-fg">
        {network ? "Can’t reach the server" : "This link can’t be used"}
      </h1>
      <p className="text-[14px] leading-relaxed text-muted">
        {network
          ? "Check your internet connection and open the link again."
          : "It may have expired (links work for 24 hours), already been used, or been replaced by a newer one. Ask the person who sent it to you for a new link."}
      </p>
    </div>
  );
}

function Welcome({
  info,
  done,
}: {
  info: OnboardingInfo | null;
  done: { employee_code: string; email: string };
}) {
  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-4 border-b border-line pb-8">
        {info && (
          <span className="text-[11px] uppercase tracking-[0.2em] text-accent">{info.organization}</span>
        )}
        <h1 className="text-3xl text-fg md:text-4xl">
          Welcome aboard{info ? `, ${info.name.split(" ")[0]}` : ""}
        </h1>
        <p className="text-[14px] leading-relaxed text-muted">
          Your details are in. A welcome email with your joining letter and E-ID card is on its way
          to <span className="text-fg">{done.email}</span>. If it hasn&rsquo;t arrived in an hour,
          check your spam folder or tell HR.
        </p>
      </div>
      <div className="flex flex-col gap-2 border border-accent/60 bg-ink p-6">
        <span className="text-[11px] uppercase tracking-[0.18em] text-muted">Your employee code</span>
        <span className="font-mono text-3xl tracking-wider text-accent">{done.employee_code}</span>
        <span className="text-[12px] text-faint">
          It is also on your ID card. With your PIN it signs you in to the employee portal.
        </span>
      </div>
    </div>
  );
}

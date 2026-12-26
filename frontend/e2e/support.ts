import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { E2E_API } from "../playwright.config";

/** The test-only control endpoints of backend/tests/e2e_server.py. */
export class Control {
  constructor(private readonly request: APIRequestContext) {}

  private async post(path: string, data: unknown) {
    const res = await this.request.post(`${E2E_API}/__e2e${path}`, { data });
    expect(res.ok(), `${path}: ${await res.text()}`).toBeTruthy();
    return res.json();
  }

  reset = () => this.post("/reset", {});
  as = (email: string, name = "") => this.post("/identity", { email, name });
  inbox = (mail: { sender: string; subject: string; text?: string; labels?: string[]; pdf_name?: string; days_ago?: number }) =>
    this.post("/inbox", mail);
  reader = (extraction: Record<string, unknown>) => this.post("/reader", extraction);
  copilot = (next: { understanding?: Record<string, unknown>; answer?: string }) =>
    this.post("/copilot", next);

  async mail(): Promise<{ to: string; from: string; subject: string; text: string; attachments: string[] }[]> {
    const res = await this.request.get(`${E2E_API}/__e2e/mail`);
    return res.json();
  }

  /** Waits until an email whose subject contains `subject` has been sent, and returns it. */
  async waitForMail(subject: string, to?: string) {
    let found: Awaited<ReturnType<Control["mail"]>>[number] | undefined;
    await expect
      .poll(
        async () => {
          found = (await this.mail()).find(
            (m) => m.subject.includes(subject) && (!to || m.to.includes(to)),
          );
          return Boolean(found);
        },
        { timeout: 30_000, message: `an email "${subject}"` },
      )
      .toBe(true);
    return found!;
  }
}

export const OWNER = { email: "owner@e2e.test", name: "Olivia Owner" };
export const ORG = "Acme Traders";

/** Signs in through the (fake) Google consent screen as `email`. */
export async function signIn(page: Page, control: Control, email: string) {
  await control.as(email);
  await page.goto("/login");
  await page.getByRole("link", { name: /Google/ }).click();
}

/** The owner's first visit: organisation, Google Drive, spreadsheet, then the dashboard. */
export async function setUpOwner(page: Page, control: Control) {
  await control.reset();
  await signIn(page, control, OWNER.email);
  await expect(page).toHaveURL(/\/onboarding/);
  await page.getByLabel("Organisation name").fill(ORG);
  await page.getByRole("button", { name: "Create organisation" }).click();
  await expect(page.getByRole("heading", { name: "Connect Google Drive." })).toBeVisible();
  await page.getByRole("link", { name: "Connect Google Drive" }).click();
  await expect(page.getByRole("heading", { name: "Create your finance spreadsheet." })).toBeVisible();
  await page.getByRole("button", { name: "Create spreadsheet" }).click();
  await page.getByRole("link", { name: "Go to dashboard →" }).click();
  await expect(page).toHaveURL(/\/dashboard/);
}

/** Opens a page from the left menu. Its links read "07 Banking": a number, then the name. */
export async function open(page: Page, item: string) {
  await page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: new RegExp(`^\\d+ ${item}$`) })
    .click();
}

const PDF = Buffer.from("%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF");
const fixture = (name: string) => `${__dirname}/fixtures/${name}`;

/** Integrations → Connect Gmail, through the (fake) Google consent screen. */
export async function connectGmail(page: Page) {
  await open(page, "Integrations");
  await page.getByRole("link", { name: "Connect Gmail" }).click();
  await expect(page).toHaveURL(/connected=gmail/);
}

/** A bank account to pay from and into. */
export async function addBankAccount(page: Page, name = "HDFC Current", opening = "500000") {
  await page.goto("/banking/accounts/new");
  await page.getByLabel("Account name").fill(name);
  await page.getByLabel("Opening balance").fill(opening);
  await page.getByRole("button", { name: "Add account" }).click();
  await expect(page.getByText(name).first()).toBeVisible();
}

export interface Hire {
  name: string;
  email: string;
  salary: string;
  joining?: string; // yyyy-mm-dd
  pin?: string;
}

/** The owner adds an employee; the employee fills in the form from the emailed
 * link in a separate browser. Returns the employee code and the browser page. */
export async function onboardEmployee(page: Page, control: Control, hire: Hire) {
  const pin = hire.pin ?? "482916";
  await page.goto("/people/new");
  await page.getByLabel("Full name").fill(hire.name);
  await page.getByLabel("Role").fill("Accountant");
  await page.getByLabel("Personal email").fill(hire.email);
  if (hire.joining) await page.getByLabel("Joining date").fill(hire.joining);
  await page.getByLabel(/salary/i).fill(hire.salary);
  await page.getByRole("button", { name: "Add and email the link" }).click();
  await expect(page.getByText(`Emailed to ${hire.email}`)).toBeVisible();

  const invite = await control.waitForMail("Your onboarding at", hire.email);
  const link = invite.text.match(/https?:\/\/\S+\/join\/\S+/)?.[0];
  expect(link, "the onboarding link in the email").toBeTruthy();

  const browser = await page.context().browser()!.newContext();
  const form = await browser.newPage();
  await form.goto(link!);
  await expect(form.getByLabel("Personal email")).toHaveValue(hire.email);
  await form.getByLabel("Date of birth").fill("1996-04-12");
  await form.getByLabel("Gender").selectOption({ index: 1 });
  await form.locator("#j-phone").fill("98765 43210");
  await form.getByLabel("Current address").fill("12, MG Road, Bengaluru 560001");
  await form.locator("#j-emergency_contact_name").fill("Sita Kumar");
  await form.getByLabel("Relation").fill("Mother");
  await form.getByLabel("Their mobile").fill("91234 56780");
  await form.locator("#j-pan").fill("ABCPE1234F");
  await form.getByLabel("Aadhaar number").fill("2341 2341 2346");
  await form.locator("#j-file-photo").setInputFiles(fixture("photo.jpg"));
  await form.locator("#j-file-pan").setInputFiles({ name: "pan.pdf", mimeType: "application/pdf", buffer: PDF });
  await form.locator("#j-file-aadhaar_front").setInputFiles(fixture("card.jpg"));
  await form.locator("#j-pin").fill(pin);
  await form.locator("#j-pin_again").fill(pin);
  await form
    .getByLabel("Terms and policies", { exact: true })
    .evaluate((el) => el.scrollTo(0, el.scrollHeight));
  const accept = form.getByRole("checkbox", { name: /I have read the terms/ });
  await expect(accept).toBeEnabled(); // only after scrolling to the end
  await accept.check();
  await form.getByRole("checkbox", { name: /I agree that/ }).check();
  await form.getByRole("button", { name: "Submit my details" }).click();
  await expect(form.getByText(/Welcome aboard/)).toBeVisible();
  const code = (await form.locator(".font-mono.text-3xl").innerText()).trim();
  return { code, pin, link: link!, form, browser };
}

/** Signs an employee in to the portal on `form` (their own browser). */
export async function portalSignIn(form: Page, code: string, pin: string, name: string) {
  await form.goto("/portal");
  await form.getByLabel("Employee code").fill(code);
  await form.getByLabel("PIN").fill(pin);
  await form.getByRole("button", { name: "Sign in" }).click();
  await expect(form.getByRole("heading", { name })).toBeVisible();
}

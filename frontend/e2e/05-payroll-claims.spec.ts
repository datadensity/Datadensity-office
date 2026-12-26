import { expect, test } from "@playwright/test";
import {
  addBankAccount,
  connectGmail,
  Control,
  onboardEmployee,
  portalSignIn,
  setUpOwner,
} from "./support";

test("payroll month: start, approve, pay, payslip emailed and in the portal; an expense claim paid back", async ({
  page,
  request,
}) => {
  const control = new Control(request);
  await setUpOwner(page, control);
  await connectGmail(page);
  await addBankAccount(page);

  const asha = { name: "Asha Rao", email: "asha@e2e.test", salary: "60000", joining: "2026-12-01" };
  const { code, pin, form, browser } = await onboardEmployee(page, control, asha);

  // --- An expense claim from the portal, approved and paid back by the owner.
  await portalSignIn(form, code, pin, asha.name);
  await form.getByRole("link", { name: "New claim" }).click();
  await form.getByLabel("Date spent").fill("2026-12-10");
  await form.getByLabel("Category").selectOption({ index: 1 });
  await form.getByLabel("What it was for").fill("Cab to client office");
  await form.getByLabel(/^Amount/).fill("850");
  await form.locator('input[type="file"]').setInputFiles(`${__dirname}/fixtures/card.jpg`);
  await form.getByRole("button", { name: "Send for approval" }).click();
  await expect(form.getByText("Cab to client office").first()).toBeVisible();

  await page.goto("/reimbursements");
  await page.getByRole("link", { name: "RMB-0001" }).click();
  await page.getByRole("button", { name: "Approve" }).click();
  await page.getByRole("button", { name: "Mark as paid" }).click();
  await control.waitForMail("Your claim RMB-0001 is approved", asha.email);
  await control.waitForMail("Your claim RMB-0001 has been paid", asha.email);
  await form.reload();
  await expect(form.getByText(/Paid/).first()).toBeVisible();

  // --- Payroll for December 2026.
  await page.goto("/payroll");
  await page.getByRole("button", { name: /^Start / }).click();
  await expect(page).toHaveURL(/\/payroll\/[0-9a-f-]{36}$/);
  await expect(page.getByText("Asha Rao").first()).toBeVisible();
  await page.getByRole("button", { name: /^Approve / }).click();
  await page.getByRole("button", { name: "Mark salaries paid" }).click();
  const payslip = await control.waitForMail("Your payslip for December 2026", asha.email);
  expect(payslip.attachments.some((a) => a.toLowerCase().endsWith(".pdf"))).toBe(true);

  // She sees the payslip in the portal.
  await form.reload();
  await expect(form.getByText(/December 2026|Dec 2026/).first()).toBeVisible();
  await browser.close();
});

import { expect, test } from "@playwright/test";
import { connectGmail, Control, onboardEmployee, open, portalSignIn, setUpOwner } from "./support";

test("onboarding by email: invite, form, welcome email, then the employee portal", async ({
  page,
  request,
}) => {
  const control = new Control(request);
  await setUpOwner(page, control);
  await connectGmail(page);

  // The owner adds Ravi; the app emails him the link; he fills in the form.
  const ravi = { name: "Ravi Kumar", email: "ravi@e2e.test", salary: "45000" };
  const { code, pin, link, form, browser } = await onboardEmployee(page, control, ravi);
  expect(code).toMatch(/^[A-Z]{2,4}-0001$/);

  // The welcome email: joining letter and E-ID card attached.
  const welcome = await control.waitForMail("Welcome to", ravi.email);
  expect(welcome.attachments.sort()).toEqual([`E-ID-${code}.png`, `Joining-letter-${code}.pdf`].sort());

  // The link works once.
  await form.goto(link);
  await expect(form.getByText(/can.t be used/i)).toBeVisible();

  // Ravi signs in to the employee portal with his code and PIN; a wrong PIN fails.
  await form.goto("/portal");
  await form.getByLabel("Employee code").fill(code);
  await form.getByLabel("PIN").fill("000000");
  await form.getByRole("button", { name: "Sign in" }).click();
  await expect(form.getByRole("heading", { name: ravi.name })).toHaveCount(0);
  await portalSignIn(form, code, pin, ravi.name);
  await browser.close();

  // The owner sees him on the People page.
  await open(page, "People");
  await page.getByRole("link", { name: /Ravi Kumar/ }).first().click();
  await expect(page.getByText(code).first()).toBeVisible();
});

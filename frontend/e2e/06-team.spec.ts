import { expect, test, type Page } from "@playwright/test";
import { addBankAccount, connectGmail, Control, open, OWNER, setUpOwner, signIn } from "./support";

const ADMIN = "admin@e2e.test";
const MEMBER = "member@e2e.test";

async function invite(page: Page, email: string, role: "Admin" | "Member") {
  await page.getByLabel("Invite by email").fill(email);
  await page.getByLabel("Role", { exact: true }).selectOption({ label: role });
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  await expect(page.getByText(email)).toBeVisible();
}

async function signOut(page: Page) {
  await page.getByRole("complementary").getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
}

test("an admin works in the owner's organisation, and replaces the owner's mailbox only when confirmed", async ({
  page,
  request,
}) => {
  const control = new Control(request);
  await setUpOwner(page, control);
  await addBankAccount(page, "HDFC Current", "10000");
  await connectGmail(page);

  await page.goto("/settings");
  await invite(page, ADMIN, "Admin");
  await invite(page, MEMBER, "Member");
  await signOut(page);

  // The admin joins at their first sign-in and sees the owner's organisation and data:
  // one spreadsheet per organisation, in the owner's Drive.
  await signIn(page, control, ADMIN);
  await expect(page).toHaveURL(/\/dashboard/);
  await open(page, "Banking");
  await expect(page.getByRole("link", { name: /HDFC Current/ }).first()).toBeVisible();
  await open(page, "People");
  await expect(page).toHaveURL(/\/people/);

  // Integrations says whose mailbox it is; the admin is asked before replacing it.
  await open(page, "Integrations");
  await expect(page.getByText(new RegExp(`^${OWNER.email} · (Last checked|Waiting)`))).toBeVisible();
  await expect(page.getByRole("link", { name: "Reconnect" })).toHaveCount(0);
  const replace = page.getByRole("link", { name: "Use my mailbox instead" });

  let asked = "";
  page.once("dialog", (d) => {
    asked = d.message();
    void d.dismiss();
  });
  await replace.click();
  expect(asked).toContain(`Replace ${OWNER.email} with your mailbox, ${ADMIN}?`);
  await expect(page).not.toHaveURL(/connected=gmail/);
  await expect(page.getByText(new RegExp(`^${OWNER.email} · (Last checked|Waiting)`))).toBeVisible();

  page.once("dialog", (d) => void d.accept());
  await replace.click();
  await expect(page).toHaveURL(/connected=gmail/);
  await expect(page.getByText(new RegExp(`^${ADMIN} · (Last checked|Waiting)`))).toBeVisible();
  await expect(page.getByRole("link", { name: "Reconnect" })).toBeVisible();
  await signOut(page);

  // A member sees the finance pages but not HR, and can't connect channels.
  await signIn(page, control, MEMBER);
  await expect(page).toHaveURL(/\/dashboard/);
  const nav = page.getByRole("navigation", { name: "Main" });
  await expect(nav.getByRole("link", { name: /^\d+ Banking$/ })).toBeVisible();
  await expect(nav.getByRole("link", { name: /^\d+ People$/ })).toHaveCount(0);
  await open(page, "Integrations");
  await expect(page.getByText("Owners and admins connect channels.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Use my mailbox instead" })).toHaveCount(0);
});

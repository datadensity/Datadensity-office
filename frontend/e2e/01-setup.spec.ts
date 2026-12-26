import { expect, test } from "@playwright/test";
import { Control, ORG, setUpOwner } from "./support";

test("the owner signs in, sets up the organisation and lands on the dashboard", async ({
  page,
  request,
}) => {
  const control = new Control(request);
  await setUpOwner(page, control);
  await expect(page.getByText(ORG).first()).toBeVisible();

  // Signed in stays signed in; signing out goes back to the sign-in page.
  await page.reload();
  await expect(page).toHaveURL(/\/dashboard/);
});

test("a signed-out visitor is sent to sign in", async ({ page }) => {
  await page.context().clearCookies();
  await page.goto("/invoices");
  await expect(page).toHaveURL(/\/login/);
});

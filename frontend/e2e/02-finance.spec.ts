import { expect, test } from "@playwright/test";
import { Control, open, setUpOwner } from "./support";

test.describe.configure({ mode: "serial" });

test("bank account, customer, invoice from draft to paid, and an expense", async ({
  page,
  request,
}) => {
  const control = new Control(request);
  await setUpOwner(page, control);

  // A bank account, so payments have somewhere to land.
  await open(page, "Banking");
  await page.getByRole("link", { name: "Add account" }).first().click();
  await page.getByLabel("Account name").fill("HDFC Current");
  await page.getByLabel("Opening balance").fill("10000");
  await page.getByRole("button", { name: "Add account" }).click();
  await expect(page.getByText("HDFC Current").first()).toBeVisible();

  // A customer.
  await page.goto("/contacts/customers/new");
  await page.getByLabel("Name").fill("Globex Pvt Ltd");
  await page.getByLabel("Email").fill("accounts@globex.test");
  await page.getByRole("button", { name: /^Add / }).click();
  await expect(page.getByText("Globex Pvt Ltd").first()).toBeVisible();

  // An invoice: one line of 2 x 5,000 at 18% GST.
  await page.goto("/invoices/new");
  await page.getByLabel("Customer").selectOption({ label: "Globex Pvt Ltd" });
  await page.getByLabel("Line 1 description").fill("Consulting, December");
  await page.getByLabel("Line 1 quantity").fill("2");
  await page.getByLabel("Line 1 unit price").fill("5000");
  await page.getByLabel("Line 1 tax rate").fill("18");
  await page.getByRole("button", { name: "Create draft" }).click();
  await expect(page).toHaveURL(/\/invoices\/[0-9a-f-]{36}$/);
  await expect(page.getByText("Globex Pvt Ltd").first()).toBeVisible();

  // Approve, send, and record the full payment into the bank account.
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await page.getByRole("button", { name: "Mark as sent" }).click();
  const balance = page.locator("dt", { hasText: "Balance due" }).locator("xpath=following-sibling::dd[1]");
  const due = (await balance.innerText()).replace(/[^0-9.]/g, "");
  await page.getByLabel(/^Record payment/).fill(due);
  await page.getByRole("button", { name: "Record payment" }).click();
  await expect(balance).toHaveText(/(^|\D)0\.00/);
  await expect(page.getByText("Payments received")).toBeVisible();
  expect(Number(due)).toBeCloseTo(11800, 2); // 2 x 5,000 + 18% GST

  // The payment moved the bank balance: 10,000 opening + 11,800 received.
  await open(page, "Banking");
  await expect(page.getByText(/21,800\.00/).first()).toBeVisible();

  // An expense, already paid from the bank.
  await page.goto("/expenses/new");
  await page.getByLabel("Category").selectOption({ index: 1 });
  await page.getByLabel("Description", { exact: true }).fill("Office internet, December");
  await page.getByLabel("Line 1 description").fill("Broadband");
  await page.getByLabel("Line 1 unit price").fill("1180");
  await page.getByRole("button", { name: "Record expense" }).click();
  await expect(page).toHaveURL(/\/expenses\/[0-9a-f-]{36}$/);
});

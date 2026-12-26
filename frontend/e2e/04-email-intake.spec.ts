import { expect, test } from "@playwright/test";
import { Control, open, setUpOwner } from "./support";


const BILL = {
  document_type: "purchase_invoice",
  summary: "Internet bill for December",
  vendor_name: "Airtel Business",
  document_number: "AIR-9921",
  issue_date: "2026-12-20",
  currency: "INR",
  subtotal: "1000.00",
  tax_total: "180.00",
  total: "1180.00",
  line_items: [{ description: "Broadband, December", quantity: "1", unit_price: "1000", tax_rate: "18", amount: "1180" }],
  expense_category: "utilities",
};

test("a bill emailed to the connected mailbox becomes a draft expense", async ({ page, request }) => {
  const control = new Control(request);
  await setUpOwner(page, control);

  // Three emails wait in the mailbox before Gmail is connected:
  await control.inbox({ sender: "Airtel <billing@airtel.test>", subject: "Invoice AIR-9921", pdf_name: "AIR-9921.pdf" });
  // sent by the owner to her own address (Gmail labels it SENT and INBOX): read,
  await control.inbox({ sender: "owner@e2e.test", subject: "Invoice for myself", labels: ["SENT", "INBOX"] });
  // sent by the owner to someone else (SENT only): never read.
  await control.inbox({ sender: "owner@e2e.test", subject: "Invoice to a client", labels: ["SENT"] });
  await control.reader(BILL);
  // The owner's own email is an instruction from a member: the copilot reads it.
  await control.copilot({ understanding: { intent: "question" }, answer: "Noted." });

  await open(page, "Integrations");
  await page.getByRole("link", { name: "Connect Gmail" }).click();
  await expect(page).toHaveURL(/connected=gmail/);

  // The bill is read and waits in Documents.
  await expect(async () => {
    await page.goto("/documents");
    await expect(page.getByText("AIR-9921.pdf").first()).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 30_000 });
  await page.getByText("AIR-9921.pdf").first().click();
  await expect(page.getByText("Airtel Business").first()).toBeVisible();
  await page.getByRole("link", { name: "Create expense" }).or(page.getByRole("button", { name: "Create expense" })).click();
  await expect(page.getByLabel("Line 1 description")).toHaveValue("Broadband, December");
  await page.getByRole("button", { name: "Record expense" }).click();
  await expect(page).toHaveURL(/\/expenses\/[0-9a-f-]{36}$/);
  await expect(page.getByText(/1,180\.00/).first()).toBeVisible();

  // The Inbox shows the self-sent email, never the one sent only to a client.
  await page.goto("/inbox");
  await page.getByRole("radio", { name: "All", exact: true }).click();
  await expect(page.getByText("Invoice AIR-9921").first()).toBeVisible();
  await expect(page.getByText("Invoice for myself").first()).toBeVisible();
  await expect(page.getByText("Invoice to a client")).toHaveCount(0);
  const all = await request.get("http://localhost:8100/__e2e/mail"); // nothing was sent
  expect(await all.json()).toEqual([]);
});

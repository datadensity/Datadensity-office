import { expect, test } from "@playwright/test";
import { Control, open, setUpOwner } from "./support";

const bill = (number: string, vendor: string, total: string) => ({
  document_type: "purchase_invoice",
  summary: `Invoice ${number} from ${vendor}`,
  vendor_name: vendor,
  document_number: number,
  issue_date: "2026-12-20",
  currency: "INR",
  total,
});

test("the copilot finds emailed invoices over an amount, including one written in an email", async ({
  page,
  request,
}) => {
  const control = new Control(request);
  await setUpOwner(page, control);

  await control.inbox({ sender: "Billing <billing@steel.test>", subject: "December supply", pdf_name: "SI-88.pdf" });
  await control.inbox({ sender: "Billing <billing@print.test>", subject: "Visiting cards", pdf_name: "P-12.pdf" });
  // No attachment and no finance word in the subject: the invoice is the email itself.
  await control.inbox({
    sender: "Orders <orders@cloud.test>",
    subject: "Your order #4411",
    text: "Thanks for your order.\nTax invoice CL-4411\nOrder total: Rs. 2,75,000.00",
  });
  await control.reader(bill("SI-88", "Tata Steel", "300000"));
  await control.reader(bill("P-12", "Quick Print", "1200"));
  await control.reader(bill("CL-4411", "Cloud Co", "275000"));

  await open(page, "Integrations");
  await page.getByRole("link", { name: "Connect Gmail" }).click();
  await expect(page).toHaveURL(/connected=gmail/);

  // The email written as a PDF is filed with the attached ones.
  await expect(async () => {
    await page.goto("/documents");
    await expect(page.getByText("Email - Your order 4411.pdf").first()).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 30_000 });

  // Integrations shows what the mail memory holds.
  await expect(async () => {
    await page.goto("/integrations");
    const memory = page.locator("section", { has: page.getByRole("heading", { name: "Mail memory" }) });
    await expect(memory.getByText("Emails")).toBeVisible({ timeout: 2_000 });
    await expect(memory.locator("dd").first()).toHaveText("3", { timeout: 2_000 });
    await expect(memory.locator("dd").nth(1)).toHaveText("3", { timeout: 2_000 }); // documents read
  }).toPass({ timeout: 30_000 });
  await expect(page.getByText("By meaning and words")).toBeVisible();

  // The question from the owner, as the copilot's model would read it.
  await control.copilot({
    understanding: {
      intent: "find_records",
      topic: "mail",
      mail_kind: "invoice",
      amount_min: "250000",
      currency: "INR",
    },
    answer: "Two invoices are above 2.5 lakh: Tata Steel and Cloud Co.",
  });
  await open(page, "Copilot");
  await page.getByRole("main").getByLabel("Message").fill("bring out all the 250000rs+ invoices from my mail");
  await page.getByRole("main").getByLabel("Message").press("Enter");

  await expect(page.getByText("Two invoices are above 2.5 lakh: Tata Steel and Cloud Co.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Documents in your email" })).toBeVisible();
  const steel = page.getByRole("link", { name: "December supply" });
  await expect(steel).toHaveAttribute("href", /^https:\/\/mail\.google\.com\/mail\/\?authuser=owner%40e2e\.test#all\//);
  await expect(steel).toHaveAttribute("target", "_blank");
  await expect(page.getByRole("link", { name: "Your order #4411" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Visiting cards" })).toHaveCount(0);
});

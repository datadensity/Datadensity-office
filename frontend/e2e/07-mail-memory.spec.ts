import { expect, test, type Page } from "@playwright/test";
import { Control, connectGmail, open, setUpOwner } from "./support";

const memoryPanel = (page: Page) =>
  page.locator("section", { has: page.getByRole("heading", { name: "Company memory" }) });

/** One of the panel's figures, by its label. */
const figure = (page: Page, label: string) =>
  memoryPanel(page).locator("dl > div", { has: page.getByText(label, { exact: true }) }).locator("dd");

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

  // Integrations shows what the company memory holds.
  await expect(async () => {
    await page.goto("/integrations");
    await expect(figure(page, "Emails")).toHaveText("3", { timeout: 2_000 });
    await expect(figure(page, "Amounts known")).toHaveText("3", { timeout: 2_000 });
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
  await expect(page.getByRole("heading", { name: "Documents found" })).toBeVisible();
  const steel = page.getByRole("link", { name: "December supply" });
  await expect(steel).toHaveAttribute("href", /^https:\/\/mail\.google\.com\/mail\/\?authuser=owner%40e2e\.test#all\//);
  await expect(steel).toHaveAttribute("target", "_blank");
  await expect(page.getByRole("link", { name: "Your order #4411" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Visiting cards" })).toHaveCount(0);
});

test("a two-year-old email and an exported WhatsApp chat are found, and stay out of Documents", async ({
  page,
  request,
}) => {
  const control = new Control(request);
  await setUpOwner(page, control);
  await control.inbox({
    sender: "Meera Shah <meera@landlord.test>",
    subject: "Lease for the Andheri office",
    text: "We agree to a deposit of three months and a lock-in of two years.",
    pdf_name: "invoice-old.pdf",
    days_ago: 730,
  });
  await connectGmail(page);

  const memory = memoryPanel(page);
  await expect(figure(page, "Emails")).toHaveText("1", { timeout: 30_000 });
  const pastEmail = memory.getByRole("listitem").filter({ hasText: "Past email" });
  await expect(pastEmail).toContainText("Complete", { timeout: 30_000 });
  await expect(pastEmail).toContainText("1 added");

  // Old chats come in through WhatsApp's own "Export chat".
  await page.getByTestId("whatsapp-export").setInputFiles({
    name: "WhatsApp Chat with Suresh Transport.txt",
    mimeType: "text/plain",
    buffer: Buffer.from(
      "14/03/24, 9:05 pm - Suresh Transport: Truck MH12 reaches Nashik on Friday\n" +
        "15/03/24, 8:00 am - Olivia: Good, send the gate pass\n",
    ),
  });
  await expect(page.getByText(/Added Suresh Transport: 2 messages/)).toBeVisible();
  await expect(figure(page, "WhatsApp")).toHaveText("2");

  // The past is searchable only: nothing was filed.
  await open(page, "Documents");
  await expect(page.getByRole("heading", { name: "Documents", exact: true })).toBeVisible();
  await expect(page.getByText("invoice-old.pdf")).toHaveCount(0);

  await open(page, "Copilot");
  const box = page.getByRole("main").getByLabel("Message");
  await control.copilot({
    understanding: { intent: "question", topic: "mail", mail_search: "lease deposit lock-in" },
    answer: "The deposit is three months, with a two-year lock-in.",
  });
  await box.fill("what did we agree for the Andheri office lease?");
  await box.press("Enter");
  await expect(page.getByText("The deposit is three months, with a two-year lock-in.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Found in the company memory" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Lease for the Andheri office" })).toHaveAttribute(
    "href",
    /^https:\/\/mail\.google\.com\//,
  );

  await control.copilot({
    understanding: { intent: "question", topic: "mail", mail_search: "truck Nashik", mail_source: "whatsapp" },
    answer: "Truck MH12 was due in Nashik on Friday.",
  });
  await box.fill("when was Suresh's truck reaching Nashik?");
  await box.press("Enter");
  await expect(page.getByText("Truck MH12 was due in Nashik on Friday.")).toBeVisible();
  await expect(page.getByRole("cell", { name: /Suresh Transport/ }).first()).toBeVisible();

  // Forgetting asks first, and the past doesn't come back by itself.
  await open(page, "Integrations");
  page.once("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Forget everything" }).click();
  await expect(page.getByText("The company memory was cleared.")).toBeVisible();
  await expect(figure(page, "Emails")).toHaveText("0");
  await expect(memory.getByRole("listitem").filter({ hasText: "Past email" })).toContainText("Stopped");
});

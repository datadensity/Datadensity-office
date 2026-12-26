import { expect, test } from "@playwright/test";
import { Control, open, setUpOwner } from "./support";

test("copilot chats are kept when the page is left, with new chat and history", async ({ page, request }) => {
  const control = new Control(request);
  await setUpOwner(page, control);
  const main = page.getByRole("main");
  const history = page.getByRole("navigation", { name: "Chat history" });
  const conversation = page.getByRole("list", { name: "Conversation" });

  // A draft, confirmed in the chat.
  await control.copilot({ understanding: { intent: "create_customer", customer_name: "Globex Retail" } });
  await open(page, "Copilot");
  await main.getByLabel("Message").fill("Add Globex Retail as a customer");
  await main.getByLabel("Message").press("Enter");
  await main.getByRole("button", { name: "Add customer" }).click();
  await expect(main.getByText("Customer added.")).toBeVisible();

  // Leaving the page and coming back shows the same chat, and what the draft became.
  await open(page, "Banking");
  await expect(page).toHaveURL(/\/banking/);
  await open(page, "Copilot");
  await expect(conversation.getByText("Add Globex Retail as a customer", { exact: true })).toBeVisible();
  await expect(main.getByRole("link", { name: "Open Globex Retail" })).toBeVisible();
  await expect(main.getByRole("button", { name: "Add customer" })).toHaveCount(0);
  await expect(history.getByRole("button", { name: /^Add Globex Retail as a customer/ })).toHaveAttribute(
    "aria-current",
    "page",
  );

  // A new chat starts empty; the earlier one stays in the history.
  await page.getByRole("button", { name: "New chat" }).click();
  await expect(main.getByRole("heading", { name: "Try" })).toBeVisible();
  await control.copilot({ understanding: { intent: "unclear", missing: "Which month do you mean?" } });
  await main.getByLabel("Message").fill("What did we spend?");
  await main.getByLabel("Message").press("Enter");
  await expect(conversation.getByText("Which month do you mean?")).toBeVisible();
  await expect(history.getByRole("listitem")).toHaveCount(2);

  // A reload opens the chat in the address bar.
  await page.reload();
  await expect(conversation.getByText("Which month do you mean?")).toBeVisible();

  // Opening the first chat from the history.
  await history.getByRole("button", { name: /^Add Globex Retail as a customer/ }).click();
  await expect(main.getByRole("link", { name: "Open Globex Retail" })).toBeVisible();
  await expect(conversation.getByText("Which month do you mean?")).toHaveCount(0);

  // Deleting a chat.
  page.once("dialog", (dialog) => void dialog.accept());
  await history.getByRole("listitem").filter({ hasText: "What did we spend?" }).hover();
  await history.getByRole("button", { name: "Delete chat: What did we spend?" }).click();
  await expect(history.getByRole("listitem")).toHaveCount(1);
});

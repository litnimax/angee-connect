import { test, expect, roleStatePath } from "@angee/e2e";
import { AccountsPage } from "../pages/accounts-page";

test.use({ storageState: roleStatePath("admin") });

test("configure the public voice origin, provision the application and sync", async ({ page }) => {
  const origin = process.env.E2E_TWILIO_WEBHOOK_ORIGIN;
  test.skip(!origin, "Set E2E_TWILIO_WEBHOOK_ORIGIN to update the authorized development account.");
  const accounts = new AccountsPage(page);
  await accounts.open(process.env.E2E_TWILIO_ACCOUNT_NAME ?? "Twilio E2E");
  await accounts.openAction("Configure voice");
  const dialog = page.getByRole("dialog", { name: "Configure voice", exact: true });
  await dialog.getByRole("textbox", { name: "Webhook base URL", exact: true }).fill(origin!);
  await dialog.getByRole("button", { name: "Configure voice", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await accounts.openAction("Provision voice application");
  await expect(page.getByText(/^Voice application ready \(/)).toBeVisible({ timeout: 20_000 });
  await accounts.openAction("Sync");
  await expect(page.getByText(/^Synced\. /)).toBeVisible({ timeout: 20_000 });
  await page.reload();
  await expect(page.getByText(origin!, { exact: false })).toBeVisible();
});

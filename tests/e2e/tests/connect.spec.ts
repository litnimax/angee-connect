import { test, expect, roleStatePath } from "@angee/e2e";
import { ConnectPage } from "../pages/connect-page";

test.use({ storageState: roleStatePath("admin") });

const collections = [
  ["/connect/calls", "Calls", "call"],
  ["/connect/recordings", "Recordings", "recording"],
  ["/connect/voice-users", "Voice Users", null],
  ["/twilio/accounts", "Accounts", "twilio account"],
  ["/twilio/numbers", "Numbers", "number"],
  ["/twilio/extensions", "Extensions", null],
  ["/twilio/callflows", "Call Flows", null],
  ["/twilio/callflow-choices", "Call Flow Choices", null],
  ["/twilio/caller-ids", "Caller IDs", null],
  ["/twilio/sip-domains", "SIP Domains", "sip domain"],
] as const;

for (const [path, name, readOnlyKind] of collections) {
  test(`${name} collection loads`, async ({ page }) => {
    const browserErrors: string[] = [];
    page.on("pageerror", (error) => browserErrors.push(error.message));
    await new ConnectPage(page).openCollection(path, name);
    if (readOnlyKind) {
      await expect(page.getByRole("button", { name: new RegExp(`^New ${readOnlyKind}$`, "i") })).toHaveCount(0);
    }
    expect(browserErrors).toEqual([]);
  });
}

test("account exposes configuration, provisioning and synchronization", async ({ page }) => {
  await new ConnectPage(page).openCollection("/twilio/accounts", "Accounts");
  await page.getByRole("link", { name: `Open ${process.env.E2E_TWILIO_ACCOUNT_NAME ?? "Twilio E2E"}`, exact: true }).click();
  await page.getByRole("button", { name: "Actions", exact: true }).click();
  await expect(page.getByRole("menuitem", { name: "Configure voice", exact: true })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "Provision voice application", exact: true })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "Sync", exact: true })).toBeVisible();
});

test("purchased number and caller ID are visible", async ({ page }) => {
  const number = process.env.E2E_TWILIO_NUMBER;
  test.skip(!number, "Set E2E_TWILIO_NUMBER after syncing an authorized account.");
  const connect = new ConnectPage(page);
  await connect.openCollection("/twilio/numbers", "Numbers");
  const imported = page.getByRole("row").filter({ hasText: number! });
  await expect(imported).toHaveCount(1);
  await expect(imported).toContainText("Call Flow");
  await imported.getByRole("link", { name: /^Open / }).click();
  await expect(page.getByRole("combobox", { name: /^Callflow:/ }))
    .toContainText(process.env.E2E_CALLFLOW_NAME ?? "Connect E2E IVR");
  await connect.openCollection("/twilio/caller-ids", "Caller IDs");
  await expect(page.getByRole("row").filter({ hasText: number! })).toHaveCount(1);
});

test("admin has the purchased caller ID and a registered browser phone", async ({ page }) => {
  const number = process.env.E2E_TWILIO_NUMBER;
  test.skip(!number, "Set E2E_TWILIO_NUMBER after configuring the voice profile.");
  const connect = new ConnectPage(page);
  await connect.openCollection("/connect/voice-users", "Voice Users");
  await page.getByRole("row").filter({ hasText: process.env.E2E_ADMIN_USERNAME ?? "admin" })
    .getByRole("link", { name: /^Open / }).click();
  await expect(page.getByRole("combobox", { name: /^Caller ID:/ })).toContainText(number!);
  await expect(page.getByRole("switch", { name: "Web phone enabled", exact: true })).toBeChecked();
  await connect.openPhone();
  await expect(page.getByText("Ready", { exact: true })).toBeVisible({ timeout: 30_000 });
});

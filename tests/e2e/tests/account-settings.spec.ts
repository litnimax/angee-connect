import { test, expect, roleStatePath, GraphQLClient, requireGraphQLData } from "@angee/e2e";
import { AccountsPage } from "../pages/accounts-page";

test.use({ storageState: roleStatePath("admin") });

test("voice configuration rejects HTTP and preserves the existing signing key", async ({ page }) => {
  const accounts = new AccountsPage(page);
  const name = process.env.E2E_TWILIO_ACCOUNT_NAME ?? "Twilio E2E";
  const api = new GraphQLClient(page.request, "/graphql/console/");
  const before = requireGraphQLData(await api.query<{ twilio_accounts: { display_name: string; config: { webhook_base_url: string } }[] }>(
    "{ twilio_accounts { display_name config } }",
  )).twilio_accounts.find((row) => row.display_name === name);
  expect(before?.config.webhook_base_url).toMatch(/^https:\/\//);
  await accounts.open(name);
  await accounts.openAction("Configure voice");
  const dialog = page.getByRole("dialog", { name: "Configure voice", exact: true });
  await expect(dialog.getByRole("textbox", { name: "Webhook base URL", exact: true })).toHaveValue(before!.config.webhook_base_url);
  await dialog.getByRole("textbox", { name: "Webhook base URL", exact: true }).fill("http://localhost:8210");
  await dialog.getByRole("button", { name: "Configure voice", exact: true }).click();
  await expect(dialog).toContainText("HTTPS origin");
  await dialog.getByRole("textbox", { name: "Webhook base URL", exact: true }).fill(before!.config.webhook_base_url);
  await dialog.getByRole("button", { name: "Configure voice", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  // The only way to prove the retained encrypted key is to use its owning token verb.
  const token = requireGraphQLData(await api.query<{ twilio_client_token: { identity: string } }>(
    "mutation { twilio_client_token { identity } }",
  ));
  expect(token.twilio_client_token.identity).toBeTruthy();
});

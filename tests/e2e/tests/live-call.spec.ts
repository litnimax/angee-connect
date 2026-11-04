import { test, expect, roleStatePath, GraphQLClient, requireGraphQLData } from "@angee/e2e";
import { ConnectPage } from "../pages/connect-page";

test.use({ storageState: roleStatePath("admin") });

test("one authorized live call through the browser phone", async ({ page, context }) => {
  test.setTimeout(90_000);
  test.skip(process.env.E2E_LIVE_CALL !== "1", "Billable: explicitly enable E2E_LIVE_CALL and set E2E_CALL_TO.");
  const destination = process.env.E2E_CALL_TO;
  if (!destination) throw new Error("E2E_CALL_TO is required for a live call.");
  await context.grantPermissions(["microphone"]);
  const connect = new ConnectPage(page);
  await connect.goto();
  await connect.openPhone();
  await expect(page.getByText("Ready", { exact: true })).toBeVisible({ timeout: 30_000 });
  const startedAt = new Date().toISOString();
  const api = new GraphQLClient(page.request, "/graphql/console/");
  await connect.call(destination);
  try {
    await expect(page.getByText("On call", { exact: true })).toBeVisible({ timeout: 60_000 });
    await expect.poll(async () => {
      const result = requireGraphQLData(await api.query<{ call_legs: { to: string; status: string; parent_external_id: string }[] }>(`
        query LiveCall($since: DateTime!) {
          call_legs(where: {created_at: {_gte: $since}}) { to status parent_external_id }
        }
      `, { since: startedAt }));
      return result.call_legs.some((leg) => leg.parent_external_id && leg.to === destination &&
        ["RINGING", "IN_PROGRESS", "COMPLETED"].includes(leg.status));
    }, { timeout: 45_000, intervals: [1_000, 2_000] }).toBe(true);
    await page.screenshot({ path: "../../.context/e2e/screenshots/live-call.png" });
  } finally {
    const hangup = page.getByRole("button", { name: "Hang up", exact: true });
    if (await hangup.isVisible()) await connect.hangUp();
  }
});

import { test as setup, loginViaApi, roleStatePath } from "@angee/e2e";

setup("authenticate admin", async ({ request }) => {
  const password = process.env.E2E_ADMIN_PASSWORD;
  if (!password) throw new Error("Set E2E_ADMIN_PASSWORD to the consuming stack's admin password.");
  await loginViaApi(request, { username: process.env.E2E_ADMIN_USERNAME ?? "admin", password });
  await request.storageState({ path: roleStatePath("admin") });
});

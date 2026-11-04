import { test, expect, roleStatePath, GraphQLClient, requireGraphQLData } from "@angee/e2e";
import { CallflowsPage } from "../pages/callflows-page";

test.use({ storageState: roleStatePath("admin") });

test("create and edit an IVR, then route a keypad choice to an extension", async ({ page }) => {
  const flows = new CallflowsPage(page);
  const api = new GraphQLClient(page.request, "/graphql/console/");
  const name = `E2E IVR ${Date.now()}`;
  let flowId: string | undefined;
  let choiceId: string | undefined;
  try {
    flowId = await flows.create(name, process.env.E2E_TWILIO_ACCOUNT_NAME ?? "Twilio E2E");
    await flows.updatePrompt("Updated welcome. Press 1 for the administrator.");
    choiceId = await flows.createChoice(name, process.env.E2E_EXTENSION ?? "100");
    const data = requireGraphQLData(await api.query<{ twilio_callflow_choices: { digits: string; callflow: { id: string }; extension: { number: string } }[] }>(`
      query Choice($id: String!) {
        twilio_callflow_choices(where: {id: {_eq: $id}}) { digits callflow { id } extension { number } }
      }
    `, { id: choiceId }));
    expect(data.twilio_callflow_choices).toEqual([{ digits: "1", callflow: { id: flowId }, extension: { number: process.env.E2E_EXTENSION ?? "100" } }]);
  } finally {
    if (choiceId) requireGraphQLData(await api.query(`mutation RemoveChoice($id: String!) { delete_twilio_callflow_choices_by_pk(id: $id) { id } }`, { id: choiceId }));
    if (flowId) requireGraphQLData(await api.query(`mutation RemoveFlow($id: String!) { delete_twilio_callflows_by_pk(id: $id) { id } }`, { id: flowId }));
  }
});

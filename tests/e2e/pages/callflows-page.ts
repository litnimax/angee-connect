import { PageObject, expect } from "@angee/e2e";

export class CallflowsPage extends PageObject {
  readonly path = "/twilio/callflows";

  async selectRelation(label: string, name: string): Promise<void> {
    await this.page.getByRole("combobox", { name: label, exact: true }).click();
    await this.page.getByRole("option", { name, exact: true }).click();
  }

  async create(name: string, account: string): Promise<string> {
    await this.goto();
    await this.page.getByRole("button", { name: "New callflow", exact: true }).click();
    await this.page.getByRole("textbox", { name: "Name", exact: true }).fill(name);
    await this.selectRelation("Account", account);
    await this.page.getByRole("textbox", { name: "Language", exact: true }).fill("en-US");
    await this.page.getByRole("textbox", { name: "Voice", exact: true }).fill("alice");
    await this.page.getByRole("textbox", { name: "Prompt Message", exact: true }).fill("Welcome. Press 1 to reach an agent.");
    await this.page.getByRole("switch", { name: "Gather Enabled", exact: true }).check();
    await this.selectRelation("Gather Input", "Keypad");
    await this.page.getByRole("button", { name: "Create", exact: true }).click();
    await expect(this.page.getByRole("button", { name: "Create", exact: true })).toHaveCount(0);
    await expect(this.page.getByRole("textbox", { name: "Name", exact: true })).toHaveValue(name);
    return new URL(this.page.url()).pathname.split("/").at(-1)!;
  }

  async updatePrompt(prompt: string): Promise<void> {
    await this.page.getByRole("textbox", { name: "Prompt Message", exact: true }).fill(prompt);
    await this.page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(this.page.getByRole("button", { name: "Save", exact: true })).toHaveCount(0);
    await this.page.reload();
    await expect(this.page.getByRole("textbox", { name: "Prompt Message", exact: true })).toHaveValue(prompt);
  }

  async createChoice(flow: string, extension: string): Promise<string> {
    await this.page.goto("/twilio/callflow-choices");
    await this.page.getByRole("button", { name: "New callflow choice", exact: true }).click();
    await this.selectRelation("Callflow", flow);
    await this.page.getByRole("textbox", { name: "Digits", exact: true }).fill("1");
    await this.selectRelation("Extension", extension);
    await this.page.getByRole("button", { name: "Create", exact: true }).click();
    await expect(this.page.getByRole("button", { name: "Create", exact: true })).toHaveCount(0);
    return new URL(this.page.url()).pathname.split("/").at(-1)!;
  }
}

import { PageObject, expect } from "@angee/e2e";

export class AccountsPage extends PageObject {
  readonly path = "/twilio/accounts";

  async open(name: string): Promise<void> {
    await this.goto();
    await this.page.getByRole("link", { name: `Open ${name}`, exact: true }).click();
    await expect(this.page.getByRole("heading", { name, exact: true })).toBeVisible();
  }

  async openAction(name: string): Promise<void> {
    await this.page.getByRole("button", { name: "Actions", exact: true }).click();
    await this.page.getByRole("menuitem", { name, exact: true }).click();
  }
}

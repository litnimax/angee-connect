import { PageObject, expect } from "@angee/e2e";

export class ConnectPage extends PageObject {
  readonly path = "/connect/calls";

  async openCollection(path: string, name: string): Promise<void> {
    await this.page.goto(path);
    await expect(this.page.getByRole("link", { name, exact: true })).toBeVisible();
    await expect(this.page.getByRole("columnheader").first()).toBeVisible();
    await expect(this.page.getByText("Something went wrong", { exact: true })).toHaveCount(0);
    await expect(this.page.getByText("Failed to load", { exact: true })).toHaveCount(0);
  }

  async openPhone(): Promise<void> {
    await this.page.getByRole("button", { name: "Phone", exact: true }).click();
  }

  async call(number: string): Promise<void> {
    await this.page.getByPlaceholder("Number or extension").fill(number);
    await this.page.getByRole("button", { name: "Call", exact: true }).click();
  }

  async hangUp(): Promise<void> {
    await this.page.getByRole("button", { name: "Hang up", exact: true }).click();
  }
}

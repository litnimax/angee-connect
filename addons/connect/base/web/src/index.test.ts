import { expectValidBaseAddon } from "@angee/app/testing";
import { describe, expect, test } from "vitest";

import connect from "./index";

describe("connect.base addon manifest", () => {
  test("satisfies the rendered-addon invariants", () => {
    expect(() => expectValidBaseAddon(connect)).not.toThrow();
  });

  test("claims the telephony resources on its list routes", () => {
    const resources = (connect.routes ?? [])
      .map((route) => route.resource)
      .filter((resource): resource is string => Boolean(resource));
    expect(resources).toEqual([
      "connect.Call",
      "connect.Recording",
      "connect.VoiceUser",
    ]);
  });
});

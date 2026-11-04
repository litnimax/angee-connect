import { composeAddons } from "@angee/app";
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

  test("composes the Connect menu and its resource navigation", () => {
    const composed = composeAddons([connect], {
      canonicalModelLabel: (model) => model,
    });
    const [root] = composed.menuComposition.logical;
    expect(root?.id).toBe("connect");
    expect(root?.children?.map((item) => item.route)).toEqual([
      "connect.calls",
      "connect.recordings",
      "connect.voiceUsers",
      "connect.settings",
    ]);
  });
});

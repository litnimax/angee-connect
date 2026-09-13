import { expectValidBaseAddon } from "@angee/app/testing";
import { describe, expect, test } from "vitest";

import twilio from "./index";

describe("connect.twilio addon manifest", () => {
  test("satisfies the rendered-addon invariants", () => {
    expect(() => expectValidBaseAddon(twilio)).not.toThrow();
  });

  test("claims the vendor resources on its list routes", () => {
    const resources = (twilio.routes ?? [])
      .map((route) => route.resource)
      .filter((resource): resource is string => Boolean(resource));
    expect(resources).toEqual([
      "twilio.TwilioAccount",
      "twilio.Number",
      "twilio.Extension",
      "twilio.Callflow",
      "twilio.CallflowChoice",
      "twilio.OutgoingCallerId",
      "twilio.SipDomain",
    ]);
  });
});

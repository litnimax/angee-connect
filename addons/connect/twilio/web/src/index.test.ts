import { composeAddons } from "@angee/app";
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

  test("composes the Twilio menu and its resource navigation", () => {
    const composed = composeAddons([twilio], {
      canonicalModelLabel: (model) => model,
    });
    const [root] = composed.menuComposition.logical;
    expect(root?.id).toBe("twilio");
    expect(root?.children?.map((item) => item.route)).toEqual([
      "twilio.accounts",
      "twilio.numbers",
      "twilio.extensions",
      "twilio.callflows",
      "twilio.callflowChoices",
      "twilio.callerIds",
      "twilio.sipDomains",
    ]);
  });

  test("contributes the account utility and phone drawer to native containers", () => {
    expect(twilio.containers?.["twilio.TwilioAccount#utilities"]).toMatchObject({
      "twilio.connect-account": { content: expect.anything() },
    });
    expect(twilio.containers?.["shell#drawers-right"]).toMatchObject({
      "twilio.phone": {
        sequence: 40,
        content: { title: "Phone", icon: "twilio-phone", render: expect.any(Function) },
      },
    });
  });
});

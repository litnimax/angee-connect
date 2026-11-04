import {
  defineBaseAddon,
  resourcePageRoutes,
  type BaseAddonRoute,
  type MenuDeclarations,
} from "@angee/app";
import { lazyRouteComponent } from "@tanstack/react-router";
import { Field, Group } from "@angee/ui";
import {
  BadgeCheck,
  Delete,
  Globe,
  Hash,
  Mic,
  MicOff,
  Phone,
  PhoneCall,
  PhoneForwarded,
  PhoneOff,
  Plug,
  RefreshCw,
  Workflow,
} from "lucide-react";

import { PhoneDrawer } from "./phone/PhoneDrawer";
import { ConnectTwilioAccountAction } from "./views/ConnectTwilioAccountAction";
import { enTwilioMessages } from "./i18n";

const TWILIO_ID = "twilio";

const ACCOUNT_MODEL = "twilio.TwilioAccount";

const twilioRoutes: readonly BaseAddonRoute[] = [
  ...resourcePageRoutes(
    "twilio.accounts",
    "/twilio/accounts",
    lazyRouteComponent(() => import("./views/AccountsPage"), "AccountsPage"),
    ACCOUNT_MODEL,
    { detailName: "twilio.account", menu: "twilio.accounts" },
  ),
  ...resourcePageRoutes(
    "twilio.numbers",
    "/twilio/numbers",
    lazyRouteComponent(() => import("./views/NumbersPage"), "NumbersPage"),
    "twilio.Number",
    { detailName: "twilio.number", menu: "twilio.numbers" },
  ),
  ...resourcePageRoutes(
    "twilio.extensions",
    "/twilio/extensions",
    lazyRouteComponent(() => import("./views/ExtensionsPage"), "ExtensionsPage"),
    "twilio.Extension",
    { detailName: "twilio.extension", menu: "twilio.extensions" },
  ),
  ...resourcePageRoutes(
    "twilio.callflows",
    "/twilio/callflows",
    lazyRouteComponent(() => import("./views/CallflowsPage"), "CallflowsPage"),
    "twilio.Callflow",
    { detailName: "twilio.callflow", menu: "twilio.callflows" },
  ),
  ...resourcePageRoutes(
    "twilio.callflowChoices",
    "/twilio/callflow-choices",
    lazyRouteComponent(
      () => import("./views/CallflowsPage"),
      "CallflowChoicesPage",
    ),
    "twilio.CallflowChoice",
    { detailName: "twilio.callflowChoice", menu: "twilio.callflowChoices" },
  ),
  ...resourcePageRoutes(
    "twilio.callerIds",
    "/twilio/caller-ids",
    lazyRouteComponent(() => import("./views/CallerIdsPage"), "CallerIdsPage"),
    "twilio.OutgoingCallerId",
    { detailName: "twilio.callerId", menu: "twilio.callerIds" },
  ),
  ...resourcePageRoutes(
    "twilio.sipDomains",
    "/twilio/sip-domains",
    lazyRouteComponent(() => import("./views/SipDomainsPage"), "SipDomainsPage"),
    "twilio.SipDomain",
    { detailName: "twilio.sipDomain", menu: "twilio.sipDomains" },
  ),
];

const twilioMenu: MenuDeclarations = {
  [TWILIO_ID]: {
    label: "Twilio",
    icon: "twilio-group",
  },
  "twilio.accounts": {
    label: "Accounts",
    icon: "twilio-accounts",
    route: "twilio.accounts",
    parent: TWILIO_ID,
  },
  "twilio.numbers": {
    label: "Numbers",
    icon: "twilio-numbers",
    route: "twilio.numbers",
    parent: TWILIO_ID,
  },
  "twilio.extensions": {
    label: "Extensions",
    icon: "twilio-extensions",
    route: "twilio.extensions",
    parent: TWILIO_ID,
  },
  "twilio.callflows": {
    label: "Call Flows",
    icon: "twilio-callflows",
    route: "twilio.callflows",
    parent: TWILIO_ID,
  },
  "twilio.callflowChoices": {
    label: "Call Flow Choices",
    icon: "twilio-callflows",
    route: "twilio.callflowChoices",
    parent: TWILIO_ID,
  },
  "twilio.callerIds": {
    label: "Caller IDs",
    icon: "twilio-caller-ids",
    route: "twilio.callerIds",
    parent: TWILIO_ID,
  },
  "twilio.sipDomains": {
    label: "SIP Domains",
    icon: "twilio-sip-domains",
    route: "twilio.sipDomains",
    parent: TWILIO_ID,
  },
};

const twilio = defineBaseAddon({
  id: TWILIO_ID,
  routes: twilioRoutes,
  menus: twilioMenu,
  containers: {
    "connect.VoiceUser#sections": {
      "twilio.endpoints": {
        sequence: 20,
        content: (
          <Group label="Twilio phone" columns={2}>
            <Field name="twilio_account" label="Twilio account" />
            <Field name="twilio_username" label="Twilio username" />
            <Field name="twilio_caller_id" label="Caller ID" />
            <Field name="twilio_client_enabled" label="Web phone enabled" />
            <Field name="twilio_client_priority" label="Web phone priority" />
            <Field name="twilio_client_ring_timeout" label="Web phone ring timeout" />
            <Field name="twilio_domain" label="SIP domain" />
            <Field name="twilio_sip_enabled" label="SIP phone enabled" />
            <Field name="twilio_sip_priority" label="SIP phone priority" />
            <Field name="twilio_sip_ring_timeout" label="SIP phone ring timeout" />
            <Field name="twilio_extension_number" label="Extension" readOnly />
          </Group>
        ),
      },
    },
    [`${ACCOUNT_MODEL}#utilities`]: {
      "twilio.connect-account": { content: <ConnectTwilioAccountAction /> },
    },
    "shell#drawers-right": {
      "twilio.phone": {
        sequence: 40,
        content: { title: "Phone", icon: "twilio-phone", render: () => <PhoneDrawer /> },
      },
    },
  },
  i18n: { twilio: enTwilioMessages },
  icons: {
    "twilio-group": Plug,
    "twilio-accounts": Plug,
    "twilio-numbers": Hash,
    "twilio-extensions": PhoneForwarded,
    "twilio-callflows": Workflow,
    "twilio-caller-ids": BadgeCheck,
    "twilio-sip-domains": Globe,
    "twilio-sync": RefreshCw,
    "twilio-validate": BadgeCheck,
    "twilio-phone": Phone,
    "twilio-call": PhoneCall,
    "twilio-hangup": PhoneOff,
    "twilio-mute": Mic,
    "twilio-muted": MicOff,
    "twilio-backspace": Delete,
  },
});

export default twilio;

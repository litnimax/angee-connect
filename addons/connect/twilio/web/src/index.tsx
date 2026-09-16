import {
  defineBaseAddon,
  resourcePageRoutes,
  type BaseAddonRoute,
} from "@angee/app";
import { resourceViewActionsSlot, type BaseMenuItem } from "@angee/ui";
import { lazyRouteComponent } from "@tanstack/react-router";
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

const TWILIO_ID = "connect-twilio";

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
  // The choices route has no menu child of its own; it highlights Call Flows.
  ...resourcePageRoutes(
    "twilio.callflowChoices",
    "/twilio/callflow-choices",
    lazyRouteComponent(
      () => import("./views/CallflowsPage"),
      "CallflowChoicesPage",
    ),
    "twilio.CallflowChoice",
    { detailName: "twilio.callflowChoice", menu: "twilio.callflows" },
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

const twilioMenu: readonly BaseMenuItem[] = [
  {
    id: TWILIO_ID,
    label: "Twilio",
    icon: "twilio-group",
    children: [
      {
        id: "twilio.accounts",
        label: "Accounts",
        icon: "twilio-accounts",
        route: "twilio.accounts",
      },
      {
        id: "twilio.numbers",
        label: "Numbers",
        icon: "twilio-numbers",
        route: "twilio.numbers",
      },
      {
        id: "twilio.extensions",
        label: "Extensions",
        icon: "twilio-extensions",
        route: "twilio.extensions",
      },
      {
        id: "twilio.callflows",
        label: "Call Flows",
        icon: "twilio-callflows",
        route: "twilio.callflows",
      },
      {
        id: "twilio.callerIds",
        label: "Caller IDs",
        icon: "twilio-caller-ids",
        route: "twilio.callerIds",
      },
      {
        id: "twilio.sipDomains",
        label: "SIP Domains",
        icon: "twilio-sip-domains",
        route: "twilio.sipDomains",
      },
    ],
  },
];

const twilio = defineBaseAddon({
  id: TWILIO_ID,
  routes: twilioRoutes,
  menus: twilioMenu,
  // "Connect account" is contributed to the accounts list's resource-view
  // actions slot (the same seam dashboards' capture action rides), scoped to
  // the accounts model, so the authored connect verb sits where the row it
  // creates lands — the resource is insert-disabled, the verb is the only door.
  slots: [
    {
      ...resourceViewActionsSlot(ACCOUNT_MODEL),
      id: "twilio.connect-account",
      content: <ConnectTwilioAccountAction />,
    },
  ],
  // The web phone rides the console's right-edge drawer seam: sticky across
  // navigation, one stripe tab. The drawer content unmounts on close, so all
  // call state lives in the session phone engine (phone/engine.ts) and this
  // panel is only its subscriber.
  drawers: [
    {
      id: "twilio-phone",
      edge: "right",
      title: "Phone",
      icon: "twilio-phone",
      sequence: 40,
      render: () => <PhoneDrawer />,
    },
  ],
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

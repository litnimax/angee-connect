import {
  defineBaseAddon,
  resourcePageRoutes,
  type BaseAddonRoute,
} from "@angee/app";
import type { BaseMenuItem } from "@angee/ui";
import { lazyRouteComponent } from "@tanstack/react-router";
import { Disc, Phone, PhoneCall, PhoneOutgoing, Users } from "lucide-react";

import { enConnectMessages } from "./i18n";

const CONNECT_ID = "connect";

const connectRoutes: readonly BaseAddonRoute[] = [
  ...resourcePageRoutes(
    "connect.calls",
    "/connect/calls",
    lazyRouteComponent(() => import("./views/CallsPage"), "CallsPage"),
    "connect.Call",
    { detailName: "connect.call", menu: "connect.calls" },
  ),
  ...resourcePageRoutes(
    "connect.recordings",
    "/connect/recordings",
    lazyRouteComponent(() => import("./views/RecordingsPage"), "RecordingsPage"),
    "connect.Recording",
    { detailName: "connect.recording", menu: "connect.recordings" },
  ),
  ...resourcePageRoutes(
    "connect.voiceUsers",
    "/connect/voice-users",
    lazyRouteComponent(() => import("./views/VoiceUsersPage"), "VoiceUsersPage"),
    "connect.VoiceUser",
    { detailName: "connect.voiceUser", menu: "connect.voiceUsers" },
  ),
];

const connectMenu: readonly BaseMenuItem[] = [
  {
    id: CONNECT_ID,
    label: "Connect",
    icon: "connect-group",
    children: [
      {
        id: "connect.calls",
        label: "Calls",
        icon: "connect-calls",
        route: "connect.calls",
      },
      {
        id: "connect.recordings",
        label: "Recordings",
        icon: "connect-recordings",
        route: "connect.recordings",
      },
      {
        id: "connect.voiceUsers",
        label: "Voice Users",
        icon: "connect-voice-users",
        route: "connect.voiceUsers",
      },
    ],
  },
];

const connect = defineBaseAddon({
  id: CONNECT_ID,
  routes: connectRoutes,
  menus: connectMenu,
  i18n: { connect: enConnectMessages },
  icons: {
    "connect-group": Phone,
    "connect-calls": PhoneCall,
    "connect-recordings": Disc,
    "connect-voice-users": Users,
    "connect-redial": PhoneOutgoing,
  },
});

export default connect;

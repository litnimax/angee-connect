import {
  defineBaseAddon,
  resourcePageRoutes,
  type BaseAddonRoute,
  type MenuDeclarations,
} from "@angee/app";
import { lazyRouteComponent } from "@tanstack/react-router";
import { Disc, Phone, PhoneCall, PhoneOutgoing, Settings, Users } from "lucide-react";

import { enConnectMessages } from "./i18n";
import { recordingAudioWidget } from "./widgets/recordingAudio";

const CONNECT_ID = "connect";

const connectRoutes: readonly BaseAddonRoute[] = [
  {
    name: "connect.settings",
    path: "/connect/settings",
    component: lazyRouteComponent(() => import("./views/ConnectSettingsPage"), "ConnectSettingsPage"),
  },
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

const connectMenu: MenuDeclarations = {
  [CONNECT_ID]: {
    label: "Connect",
    icon: "connect-group",
  },
  "connect.calls": {
    label: "Calls",
    icon: "connect-calls",
    route: "connect.calls",
    parent: CONNECT_ID,
  },
  "connect.recordings": {
    label: "Recordings",
    icon: "connect-recordings",
    route: "connect.recordings",
    parent: CONNECT_ID,
  },
  "connect.voiceUsers": {
    label: "Voice Users",
    icon: "connect-voice-users",
    route: "connect.voiceUsers",
    parent: CONNECT_ID,
  },
  "connect.settings": {
    label: "Connect Settings",
    icon: "connect-settings",
    route: "connect.settings",
    parent: CONNECT_ID,
  },
};

const connect = defineBaseAddon({
  id: CONNECT_ID,
  routes: connectRoutes,
  menus: connectMenu,
  widgets: { "connect-recording-audio": recordingAudioWidget },
  i18n: { connect: enConnectMessages },
  icons: {
    "connect-group": Phone,
    "connect-calls": PhoneCall,
    "connect-recordings": Disc,
    "connect-voice-users": Users,
    "connect-redial": PhoneOutgoing,
    "connect-settings": Settings,
  },
});

export default connect;

export { PhoneWorkspace } from "./PhoneWorkspace";

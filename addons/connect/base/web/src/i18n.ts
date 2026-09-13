import { createNamespaceT } from "@angee/ui";

export const enConnectMessages: Record<string, string> = {
  "col.direction": "Direction",
  "col.medium": "Medium",
  "col.status": "Status",
  "col.caller": "Caller",
  "col.called": "Called",
  "col.partner": "Partner",
  "col.duration": "Duration",
  "col.created": "Created",
  "col.externalId": "External ID",
  "col.transcript": "Transcript",
  "col.summary": "Summary",
  "col.user": "User",
  "col.active": "Active",
  "col.originateBackend": "Originate Backend",
  "form.details": "Details",
  "form.analysis": "Analysis",
  "form.errors": "Errors",
  "form.recording": "Recording",
  "form.profile": "Profile",
  "form.voicemail": "Voicemail",
  "action.redial": "Redial",
};

export const useConnectT = createNamespaceT("connect", enConnectMessages);

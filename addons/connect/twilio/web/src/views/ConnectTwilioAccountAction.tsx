import * as React from "react";
import type { ActionOutcome } from "@angee/refine";
import {
  ActionFormDialog,
  Button,
  Glyph,
  useAuthoredResourceMutation,
  type ActionArg,
  type ActionDescriptor,
  type ActionFormContext,
} from "@angee/ui";

import { ConnectTwilioAccountDocument } from "../documents.console";
import { useTwilioT } from "../i18n";

const ACCOUNT_MODEL = "twilio.TwilioAccount";
// The connect verb lands a new row on the accounts surface.
const CONNECT_INVALIDATE = [ACCOUNT_MODEL];
const NO_CONTEXT: ActionFormContext = { record: null, selectedIds: [] };

/**
 * "Connect account" — the authored typed-args entry to `twilio.TwilioAccount`,
 * contributed to the accounts list's resource-view actions slot (the resource
 * is insert-disabled; this verb is the only door). The dialog composes the
 * shared owners only — `ActionFormDialog` for collection and
 * `useAuthoredResourceMutation` for the `connect_twilio_account` verb. The
 * mutation verifies the credentials against Twilio before persisting and
 * returns the created account node (no in-band envelope), so `submit`
 * synthesizes the `ok` outcome; a thrown verification failure surfaces as the
 * dialog's form-level error.
 */
export function ConnectTwilioAccountAction(): React.ReactElement {
  const t = useTwilioT();
  const [open, setOpen] = React.useState(false);
  const [connect] = useAuthoredResourceMutation(ConnectTwilioAccountDocument, {
    invalidateModels: CONNECT_INVALIDATE,
  });

  const submit = React.useCallback(
    async (values: Record<string, unknown>): Promise<ActionOutcome> => {
      const data = await connect({
        name: typeof values.name === "string" ? values.name : "",
        accountSid: typeof values.accountSid === "string" ? values.accountSid : "",
        authToken: typeof values.authToken === "string" ? values.authToken : "",
        webhookBaseUrl:
          typeof values.webhookBaseUrl === "string" ? values.webhookBaseUrl : "",
        apiKeySid: typeof values.apiKeySid === "string" ? values.apiKeySid : "",
        apiKeySecret:
          typeof values.apiKeySecret === "string" ? values.apiKeySecret : "",
      });
      if (!data?.connect_twilio_account.id) {
        return { ok: false, message: t("action.noResult") };
      }
      return { ok: true, message: t("action.connected") };
    },
    [connect, t],
  );

  const connectArgs = React.useMemo<readonly ActionArg[]>(
    () => [
      { name: "name", label: t("arg.name") },
      { name: "accountSid", label: t("arg.accountSid") },
      { name: "authToken", widget: "password", label: t("arg.authToken") },
      { name: "webhookBaseUrl", label: t("arg.webhookBaseUrl"), optional: true },
      { name: "apiKeySid", label: t("arg.apiKeySid"), optional: true },
      { name: "apiKeySecret", widget: "password", label: t("arg.apiKeySecret"), optional: true },
    ],
    [t],
  );

  const connectAction = React.useMemo<ActionDescriptor>(
    () => ({
      id: "connect-account",
      label: t("action.connect"),
      args: connectArgs,
      submit,
    }),
    [t, connectArgs, submit],
  );

  return (
    <>
      <Button type="button" variant="ghost" size="sm" onClick={() => setOpen(true)}>
        <Glyph name="twilio-accounts" className="size-4" />
        {t("action.connect")}
      </Button>
      {/* Mount per invocation so the dialog's react-hook-form re-seeds each open. */}
      {open ? (
        <ActionFormDialog
          action={connectAction}
          context={NO_CONTEXT}
          open
          onOpenChange={setOpen}
        />
      ) : null}
    </>
  );
}

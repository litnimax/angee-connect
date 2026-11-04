import * as React from "react";
import { extractActionOutcome } from "@angee/refine";
import {
  Action,
  Column,
  Facet,
  Field,
  Form,
  Group,
  List,
  ResourceList,
  useRecordActionMutation,
  useAuthoredResourceMutation,
} from "@angee/ui";
import type { ActionFieldName } from "@angee/gql/console/actions";

import { useTwilioT } from "../i18n";
import { ConfigureTwilioVoiceDocument } from "../documents.console";

const ACCOUNT_MODEL = "twilio.TwilioAccount";
// Sync reconciles the vendor rows from Twilio, so it invalidates the account
// and every surface the reconciliation lands on. Stable ref so the derived
// sync hook memoizes its invalidation.
const SYNC_INVALIDATE = [
  ACCOUNT_MODEL,
  "twilio.Number",
  "twilio.OutgoingCallerId",
  "twilio.SipDomain",
];

/**
 * Connected Twilio accounts — a `ResourceList` over the read-only
 * `twilio.TwilioAccount` resource. An account is created only through the
 * authored `connect_twilio_account` verb (the "Connect account" utility
 * action, see ConnectTwilioAccountAction), so this page lists, inspects, and
 * syncs; it never inserts or edits an account inline. `sync_twilio_account` is
 * the framework's derived single-id record action.
 */
export function AccountsPage(): React.ReactElement {
  const t = useTwilioT();
  const [sync] = useRecordActionMutation<ActionFieldName>("sync_twilio_account", {
    invalidateModels: SYNC_INVALIDATE,
  });
  const [provision] = useRecordActionMutation<ActionFieldName>("provision_twilio_voice_app", {
    invalidateModels: [ACCOUNT_MODEL],
  });
  const [configure] = useAuthoredResourceMutation(ConfigureTwilioVoiceDocument, {
    invalidateModels: [ACCOUNT_MODEL],
  });

  return (
    <ResourceList resource={ACCOUNT_MODEL} placement="inline" routed hideCreate>
      <List resource={ACCOUNT_MODEL}>
        <Facet field="lifecycle" label={t("col.lifecycle")} />
        <Column field="display_name" header={t("col.name")} />
        <Column field="lifecycle" widget="statusBadge" header={t("col.lifecycle")} />
        <Column field="runtime_status" header={t("col.runtimeStatus")} />
        <Column field="sync_stage" header={t("col.syncStage")} />
        <Column field="last_sync_completed_at" header={t("col.lastSyncCompleted")} />
        <Column field="updated_at" />
      </List>
      <Form resource={ACCOUNT_MODEL}>
        <Group label={t("form.details")} columns={2}>
          <Field name="display_name" readOnly />
          <Field name="lifecycle" readOnly widget="statusBadge" />
          <Field name="config" readOnly />
        </Group>
        <Group label={t("form.sync")} columns={2}>
          <Field name="sync_stage" readOnly />
          <Field name="last_sync_completed_at" readOnly />
        </Group>
        <Action
          id="sync"
          label={t("action.sync")}
          icon="twilio-sync"
          run={sync}
        />
        <Action
          id="configure-voice"
          label="Configure voice"
          permission="write"
          args={[
            { name: "webhookBaseUrl", label: "Webhook base URL", fromContext: ({ record }) =>
              (record?.config as Record<string, unknown> | undefined)?.webhook_base_url ?? "" },
            { name: "apiKeySid", label: "API key SID", optional: true },
            { name: "apiKeySecret", label: "API key secret", widget: "password", optional: true,
              description: "Leave both key fields blank to keep the current key." },
          ]}
          submit={async (values, { record }) => extractActionOutcome(await configure({
            id: String(record?.id),
            webhookBaseUrl: String(values.webhookBaseUrl ?? ""),
            apiKeySid: String(values.apiKeySid ?? ""),
            apiKeySecret: String(values.apiKeySecret ?? ""),
          }), "configure_twilio_voice")}
        />
        <Action id="provision-voice" label="Provision voice application" permission="write" run={provision} />
      </Form>
    </ResourceList>
  );
}

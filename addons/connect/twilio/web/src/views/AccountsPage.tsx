import * as React from "react";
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
} from "@angee/ui";
import type { ActionFieldName } from "@angee/gql/console/actions";

import { useTwilioT } from "../i18n";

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
 * authored `connect_twilio_account` verb (the "Connect account" resource-view
 * action, see ConnectTwilioAccountAction), so this page lists, inspects, and
 * syncs; it never inserts or edits an account inline. `sync_twilio_account` is
 * the framework's derived single-id record action.
 */
export function AccountsPage(): React.ReactElement {
  const t = useTwilioT();
  const [sync] = useRecordActionMutation<ActionFieldName>("sync_twilio_account", {
    invalidateModels: SYNC_INVALIDATE,
  });

  return (
    <ResourceList resource={ACCOUNT_MODEL} placement="inline" routed>
      <List resource={ACCOUNT_MODEL}>
        <Facet field="lifecycle" label={t("col.lifecycle")} />
        <Column field="display_name" header={t("col.name")} />
        <Column field="lifecycle" widget="statusBadge" header={t("col.lifecycle")} />
        <Column field="runtime_status" header={t("col.runtimeStatus")} />
        <Column field="last_sync_status" header={t("col.lastSyncStatus")} />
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
          <Field name="last_sync_status" readOnly />
          <Field name="last_sync_completed_at" readOnly />
        </Group>
        <Action
          id="sync"
          label={t("action.sync")}
          icon="twilio-sync"
          run={sync}
        />
      </Form>
    </ResourceList>
  );
}

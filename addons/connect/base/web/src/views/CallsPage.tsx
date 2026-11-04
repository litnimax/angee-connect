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

import { useConnectT } from "../i18n";

const CALL_MODEL = "connect.Call";
// Stable ref so the derived redial hook memoizes its invalidation.
const CALL_INVALIDATE = [CALL_MODEL];

/**
 * The call ledger — a `ResourceList` over the `connect.Call` resource.
 * Calls are assembled exclusively by the provider webhook verbs, so this page
 * edits human notes while transport facts remain read-only. `redial` is the
 * framework's derived single-id record action dispatching to the session user's
 * own voice profile. Composes `@angee/ui` only — no hand-rolled pane.
 */
export function CallsPage(): React.ReactElement {
  const t = useConnectT();
  const [redial] = useRecordActionMutation<ActionFieldName>("redial", {
    invalidateModels: CALL_INVALIDATE,
  });
  const [analyze] = useRecordActionMutation<ActionFieldName>("analyze_call", {
    invalidateModels: CALL_INVALIDATE,
  });

  return (
    <ResourceList resource={CALL_MODEL} placement="inline" routed hideCreate>
      <List resource={CALL_MODEL}>
        <Facet field="direction" label={t("col.direction")} />
        <Facet field="status" label={t("col.status")} />
        <Facet field="medium" label={t("col.medium")} />
        <Column field="direction" widget="statusBadge" header={t("col.direction")} />
        <Column field="medium" widget="statusBadge" header={t("col.medium")} />
        <Column field="status" widget="statusBadge" header={t("col.status")} />
        <Column field="caller" header={t("col.caller")} />
        <Column field="called" header={t("col.called")} />
        <Column field="partner" header={t("col.partner")} />
        <Column field="duration" header={t("col.duration")} />
        <Column field="created_at" header={t("col.created")} />
      </List>
      <Form resource={CALL_MODEL}>
        <Group label={t("form.notes")}>
          <Field name="notes" widget="textarea" />
        </Group>
        <Group label={t("form.details")} columns={2}>
          <Field name="caller" readOnly />
          <Field name="called" readOnly />
          <Field name="direction" readOnly widget="statusBadge" />
          <Field name="medium" readOnly widget="statusBadge" />
          <Field name="status" readOnly widget="statusBadge" />
          <Field name="duration" readOnly />
        </Group>
        <Group label={t("form.analysis")} columns={2}>
          <Field name="transcript" readOnly />
          <Field name="summary" readOnly />
        </Group>
        <Group label={t("form.errors")} columns={2}>
          <Field name="has_error" readOnly />
          <Field name="error_code" readOnly />
          <Field name="error_message" readOnly />
        </Group>
        <Action
          id="analyze" label={t("action.analyze")} run={analyze}
        />
        <Action
          id="redial"
          label={t("action.redial")}
          icon="connect-redial"
          run={redial}
        />
      </Form>
    </ResourceList>
  );
}

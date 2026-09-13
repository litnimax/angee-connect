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

const CALLER_ID_MODEL = "twilio.OutgoingCallerId";
// Stable ref so the derived validate hook memoizes its invalidation.
const CALLER_ID_INVALIDATE = [CALLER_ID_MODEL];

/**
 * Outbound caller IDs — the `twilio.OutgoingCallerId` surface. The identity
 * facts are editable; the verification lifecycle is Twilio's:
 * `validate_twilio_caller_id` (the framework's derived single-id record
 * action) starts the vendor phone verification, so `status` and
 * `validation_code` render read-only.
 */
export function CallerIdsPage(): React.ReactElement {
  const t = useTwilioT();
  const [validate] = useRecordActionMutation<ActionFieldName>(
    "validate_twilio_caller_id",
    { invalidateModels: CALLER_ID_INVALIDATE },
  );

  return (
    <ResourceList resource={CALLER_ID_MODEL} placement="inline" routed>
      <List resource={CALLER_ID_MODEL}>
        <Facet field="kind" label={t("col.kind")} />
        <Facet field="status" label={t("col.status")} />
        <Column field="friendly_name" header={t("col.friendlyName")} />
        <Column field="number" header={t("col.number")} />
        <Column field="kind" widget="statusBadge" header={t("col.kind")} />
        <Column field="status" widget="statusBadge" header={t("col.status")} />
        <Column field="is_default" header={t("col.default")} />
        <Column field="updated_at" />
      </List>
      <Form resource={CALLER_ID_MODEL}>
        <Group label={t("form.details")} columns={2}>
          <Field name="friendly_name" />
          <Field name="number" />
          <Field name="kind" />
          <Field name="is_default" />
          <Field name="account" />
          <Field name="status" readOnly widget="statusBadge" />
          <Field name="validation_code" readOnly />
        </Group>
        <Action
          id="validate"
          label={t("action.validate")}
          icon="twilio-validate"
          run={validate}
        />
      </Form>
    </ResourceList>
  );
}

import * as React from "react";
import { Column, Facet, Field, Form, Group, List, ResourceList } from "@angee/ui";

import { useTwilioT } from "../i18n";

const NUMBER_MODEL = "twilio.Number";

/**
 * Inbound DIDs — the `twilio.Number` routing surface. Numbers are imported by
 * the account sync (insert-disabled), so the vendor facts stay read-only and
 * the operator edits only the routing decision: the destination and the
 * ignore flag.
 */
export function NumbersPage(): React.ReactElement {
  const t = useTwilioT();
  return (
    <ResourceList resource={NUMBER_MODEL} placement="inline" routed hideCreate>
      <List resource={NUMBER_MODEL}>
        <Facet field="destination" label={t("col.destination")} />
        <Facet field="is_ignored" label={t("col.ignored")} />
        <Column field="phone_number" header={t("col.phoneNumber")} />
        <Column field="friendly_name" header={t("col.friendlyName")} />
        <Column field="destination" widget="statusBadge" header={t("col.destination")} />
        <Column field="account" header={t("col.account")} />
        <Column field="is_ignored" header={t("col.ignored")} />
        <Column field="updated_at" />
      </List>
      <Form resource={NUMBER_MODEL}>
        <Group label={t("form.details")} columns={2}>
          <Field name="phone_number" readOnly />
          <Field name="friendly_name" readOnly />
          <Field name="external_id" readOnly />
          <Field name="account" readOnly />
        </Group>
        <Group label={t("form.routing")} columns={2}>
          <Field name="destination" />
          <Field name="is_ignored" />
          <Field name="voice_user" />
          <Field name="callflow" />
        </Group>
      </Form>
    </ResourceList>
  );
}

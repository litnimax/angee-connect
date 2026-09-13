import * as React from "react";
import { Column, Field, Form, Group, List, ResourceList } from "@angee/ui";

import { useTwilioT } from "../i18n";

const EXTENSION_MODEL = "twilio.Extension";

/**
 * Internal extensions — the thin `twilio.Extension` config surface: the dialed
 * number and where it routes, per account. A thin `ResourceList`.
 */
export function ExtensionsPage(): React.ReactElement {
  const t = useTwilioT();
  return (
    <ResourceList resource={EXTENSION_MODEL} placement="inline" routed>
      <List resource={EXTENSION_MODEL}>
        <Column field="number" header={t("col.number")} />
        <Column field="destination" widget="statusBadge" header={t("col.destination")} />
        <Column field="account" header={t("col.account")} />
        <Column field="updated_at" />
      </List>
      <Form resource={EXTENSION_MODEL}>
        <Group label={t("form.details")} columns={2}>
          <Field name="account" />
          <Field name="number" />
          <Field name="destination" />
          <Field name="voice_user" />
          <Field name="callflow" />
        </Group>
      </Form>
    </ResourceList>
  );
}

import * as React from "react";
import { Column, Field, Form, Group, List, ResourceList } from "@angee/ui";

import { useTwilioT } from "../i18n";

const CALLFLOW_MODEL = "twilio.Callflow";
const CALLFLOW_CHOICE_MODEL = "twilio.CallflowChoice";

/**
 * IVR nodes — the editable `twilio.Callflow` config surface: the spoken
 * prompt, the gather settings, and the per-node recording/voicemail flags.
 * A thin `ResourceList`.
 */
export function CallflowsPage(): React.ReactElement {
  const t = useTwilioT();
  return (
    <ResourceList resource={CALLFLOW_MODEL} placement="inline" routed>
      <List resource={CALLFLOW_MODEL}>
        <Column field="name" header={t("col.name")} />
        <Column field="language" header={t("col.language")} />
        <Column field="voice" header={t("col.voice")} />
        <Column field="gather_enabled" header={t("col.gatherEnabled")} />
        <Column field="account" header={t("col.account")} />
        <Column field="updated_at" />
      </List>
      <Form resource={CALLFLOW_MODEL}>
        <Field name="name" title />
        <Group label={t("form.details")} columns={2}>
          <Field name="account" />
          <Field name="language" />
          <Field name="voice" />
          <Field name="record_calls" />
          <Field name="voicemail_enabled" />
        </Group>
        <Group label={t("form.prompt")} columns={2}>
          <Field name="prompt_message" />
          <Field name="invalid_input_message" />
        </Group>
        <Group label={t("form.gather")} columns={2}>
          <Field name="gather_enabled" />
          <Field name="gather_input" />
          <Field name="gather_timeout" />
          <Field name="gather_digits" />
        </Group>
      </Form>
    </ResourceList>
  );
}

/**
 * Gather choices — the editable `twilio.CallflowChoice` config surface: one
 * digit/speech branch of an IVR node routing to an extension. Routed under its
 * own resource route; the menu highlights Call Flows.
 */
export function CallflowChoicesPage(): React.ReactElement {
  const t = useTwilioT();
  return (
    <ResourceList resource={CALLFLOW_CHOICE_MODEL} placement="inline" routed>
      <List resource={CALLFLOW_CHOICE_MODEL}>
        <Column field="callflow" header={t("col.callflow")} />
        <Column field="digits" header={t("col.digits")} />
        <Column field="speech" header={t("col.speech")} />
        <Column field="extension" header={t("col.extension")} />
      </List>
      <Form resource={CALLFLOW_CHOICE_MODEL}>
        <Group label={t("form.details")} columns={2}>
          <Field name="callflow" />
          <Field name="digits" />
          <Field name="speech" />
          <Field name="extension" />
        </Group>
      </Form>
    </ResourceList>
  );
}

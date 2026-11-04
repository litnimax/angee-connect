import * as React from "react";
import { Column, Facet, Field, Form, Group, List, ResourceList } from "@angee/ui";

import { useConnectT } from "../i18n";

const VOICE_USER_MODEL = "connect.VoiceUser";

/**
 * Voice profiles — the managed `connect.VoiceUser` config surface. One profile
 * per agent: recording/voicemail preferences, greeting, speech language/voice,
 * and the telephony backend the user's originations dispatch to. The provider
 * donor fields stay with their provider addon's surfaces.
 */
export function VoiceUsersPage(): React.ReactElement {
  const t = useConnectT();
  return (
    <ResourceList resource={VOICE_USER_MODEL} placement="inline" routed>
      <List resource={VOICE_USER_MODEL}>
        <Facet field="active" label={t("col.active")} />
        <Facet field="originate_backend" label={t("col.originateBackend")} />
        <Column field="user" header={t("col.user")} />
        <Column field="active" header={t("col.active")} />
        <Column field="originate_backend" header={t("col.originateBackend")} />
        <Column field="updated_at" />
      </List>
      <Form resource={VOICE_USER_MODEL}>
        <Group label={t("form.profile")} columns={2}>
          <Field name="user" createOnly />
          <Field name="active" />
          <Field name="originate_backend" />
          <Field name="record_calls" />
          <Field name="language" />
          <Field name="voice" />
          <Field name="greeting_message" />
        </Group>
        <Group label={t("form.voicemail")} columns={2}>
          <Field name="voicemail_enabled" />
          <Field name="voicemail_prompt" />
          <Field name="missed_calls_notify" />
        </Group>
      </Form>
    </ResourceList>
  );
}

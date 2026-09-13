import * as React from "react";
import { Column, Facet, Field, Form, Group, List, ResourceList } from "@angee/ui";

import { useConnectT } from "../i18n";

const RECORDING_MODEL = "connect.Recording";

/**
 * The recordings surface — a `ResourceList` over the read-only
 * `connect.Recording` resource. Recordings land from the provider webhooks and
 * the transcription pipeline, so this page lists and inspects only.
 */
export function RecordingsPage(): React.ReactElement {
  const t = useConnectT();
  return (
    <ResourceList resource={RECORDING_MODEL} placement="inline" routed>
      <List resource={RECORDING_MODEL}>
        <Facet field="status" label={t("col.status")} />
        <Column field="external_id" header={t("col.externalId")} />
        <Column field="status" widget="statusBadge" header={t("col.status")} />
        <Column field="duration" header={t("col.duration")} />
        <Column field="transcript" header={t("col.transcript")} />
        <Column field="summary" header={t("col.summary")} />
        <Column field="created_at" header={t("col.created")} />
      </List>
      <Form resource={RECORDING_MODEL}>
        <Group label={t("form.recording")} columns={2}>
          <Field name="media_url" readOnly />
        </Group>
        <Group label={t("form.analysis")} columns={2}>
          <Field name="transcript" readOnly />
          <Field name="summary" readOnly />
        </Group>
      </Form>
    </ResourceList>
  );
}

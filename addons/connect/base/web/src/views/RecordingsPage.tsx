import * as React from "react";
import { Action, Column, Facet, Field, Form, Group, List, ResourceList, useRecordActionMutation } from "@angee/ui";
import type { ActionFieldName } from "@angee/gql/console/actions";

import { useConnectT } from "../i18n";

const RECORDING_MODEL = "connect.Recording";

/**
 * The recordings surface — a `ResourceList` over the read-only
 * `connect.Recording` resource. Recordings land from the provider webhooks and
 * the transcription pipeline, so this page lists and inspects only.
 */
export function RecordingsPage(): React.ReactElement {
  const t = useConnectT();
  const [makeSummary] = useRecordActionMutation<ActionFieldName>("make_summary", {
    invalidateModels: [RECORDING_MODEL, "connect.Call"],
  });
  return (
    <ResourceList resource={RECORDING_MODEL} placement="inline" routed hideCreate>
      <List resource={RECORDING_MODEL}>
        <Facet field="status" label={t("col.status")} />
        <Column field="external_id" header={t("col.externalId")} />
        <Column field="status" widget="statusBadge" header={t("col.status")} />
        <Column field="duration" header={t("col.duration")} />
        <Column field="transcription_pending" header={t("col.analysisPending")} />
        <Column field="transcription_error" header={t("col.analysisError")} />
        <Column field="summary" header={t("col.summary")} />
        <Column field="created_at" header={t("col.created")} />
      </List>
      <Form resource={RECORDING_MODEL}>
        <Field name="summary" widget="textarea" body readOnly />
        <Group label={t("form.recording")} columns={1}>
          <Field name="audio_url" widget="connect-recording-audio" label={t("form.audio")} readOnly />
        </Group>
        <Group label={t("form.processing")} columns={2}>
          <Field name="transcription_pending" label={t("col.analysisPending")} readOnly />
          <Field name="transcription_error" label={t("col.analysisError")} readOnly />
        </Group>
        <Group label={t("form.analysis")} columns={1}>
          <Field name="transcript" widget="textarea" body={false} readOnly />
        </Group>
        <Action id="make-summary" label={t("action.makeSummary")} run={makeSummary} />
      </Form>
    </ResourceList>
  );
}

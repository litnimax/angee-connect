import * as React from "react";
import { useAuthoredQuery } from "@angee/refine";
import { EmptyState, ErrorBanner, Field, FormView, Group, SettingsShell, SkeletonStatus } from "@angee/ui";

import { ConnectSettingsDocument } from "../documents.console";
import { useConnectT } from "../i18n";

export function ConnectSettingsPage(): React.ReactElement {
  const t = useConnectT();
  const settings = useAuthoredQuery(ConnectSettingsDocument, {}, { models: ["connect.ConnectSettings"] });
  const id = settings.data?.current_connect_settings?.id;
  return <SettingsShell maxWidth="1100" gap="6">
    {settings.error ? <ErrorBanner title={t("settings.loadFailed")} description={settings.error.message} />
      : settings.isPending ? <SkeletonStatus label={t("settings.loading")} />
      : !id ? <EmptyState title={t("settings.adminOnly")} />
      : <FormView resource="connect.ConnectSettings" id={id} title={t("settings.title")}>
        <Group label={t("settings.automaticAnalysis")}>
          <Field name="enable_transcription" widget="switch" label={t("settings.enableTranscription")} />
          <Field name="enable_summary" widget="switch" label={t("settings.enableSummary")} />
          <Field name="summary_prompt" widget="textarea" label={t("settings.summaryPrompt")} />
        </Group>
      </FormView>}
  </SettingsShell>;
}

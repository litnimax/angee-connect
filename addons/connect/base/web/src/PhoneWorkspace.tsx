import * as React from "react";
import { Action, Button, Column, Field, Form, Glyph, Group, List, ResourceList, Tabs, useRecordActionMutation } from "@angee/ui";
import type { ActionFieldName } from "@angee/gql/console/actions";

import { useConnectT } from "./i18n";

/** The phone's ledger and personal shortcuts reuse the native resource surfaces. */
export function PhoneWorkspace({ currentCallId, number, onDial, canDial }: {
  currentCallId?: string;
  number: string;
  onDial: (number: string) => void;
  canDial: boolean;
}): React.ReactElement {
  const t = useConnectT();
  const [analyze] = useRecordActionMutation<ActionFieldName>("analyze_call", {
    invalidateModels: ["connect.Call", "connect.Recording"],
  });
  const [tab, setTab] = React.useState("history");
  const [recordId, setRecordId] = React.useState<string | null | undefined>();
  const [favoriteId, setFavoriteId] = React.useState<string | null | undefined>();
  const [favoriteNumber, setFavoriteNumber] = React.useState<string>();
  React.useEffect(() => {
    if (currentCallId) {
      setRecordId(currentCallId);
      setTab("history");
    }
  }, [currentCallId]);

  const renderDialNumber = (value: unknown): React.ReactNode => {
    const destination = String(value ?? "").trim();
    return (
      <span className="inline-flex items-center gap-1 whitespace-nowrap">
        <span>{destination || "-"}</span>
        {/^[+]?\d[\d ().-]*$/.test(destination) ? (
          <Button type="button" variant="ghost" size="iconSm" disabled={!canDial}
            aria-label={`${t("phone.call")} ${destination}`} title={`${t("phone.call")} ${destination}`}
            onClick={(event) => { event.stopPropagation(); onDial(destination); }}>
            <Glyph name="connect-redial" decorative className="size-3.5" />
          </Button>
        ) : null}
      </span>
    );
  };

  return (
    <Tabs value={tab} onValueChange={(value) => setTab(String(value))} className="min-h-0 flex-1">
      <Tabs.List className="px-3">
        <Tabs.Tab value="history">{t("phone.history")}</Tabs.Tab>
        <Tabs.Tab value="favorites">{t("phone.favorites")}</Tabs.Tab>
      </Tabs.List>
      <Tabs.Panel value="history" className="min-h-80">
        {recordId ? <Button variant="ghost" size="sm" onClick={() => setRecordId(undefined)}>
          {t("phone.backToHistory")}
        </Button> : null}
        <ResourceList resource="connect.Call" scope="local" placement="inline" presentation="embedded" hideCreate
          recordId={recordId} onSelect={setRecordId} onClose={() => setRecordId(undefined)}
          pageSize={10} order={{ created_at: "desc" }}>
          <List>
            <Column field="caller" interactive render={(row) => renderDialNumber(row.caller)} />
            <Column field="called" interactive render={(row) => renderDialNumber(row.called)} />
            <Column field="status" widget="statusBadge" />
            <Column field="created_at" />
          </List>
          <Form>
            <Group label={t("form.notes")}>
              <Field name="notes" widget="textarea" />
            </Group>
            <Group label={t("form.details")} columns={2}>
              <Field name="caller" readOnly />
              <Field name="called" readOnly />
              <Field name="status" readOnly widget="statusBadge" />
              <Field name="duration" readOnly />
            </Group>
            <Group label={t("form.analysis")}>
              <Field name="summary" widget="textarea" readOnly />
              <Field name="transcript" widget="textarea" readOnly />
            </Group>
            <Action id="analyze" label={t("action.analyze")} run={analyze} />
            <Action id="save-number" label={t("phone.saveNumber")} run={({ record }) => {
              if (!record) return;
              setFavoriteNumber(String(String(record.direction).toLowerCase() === "incoming" ? record.caller : record.called));
              setFavoriteId(null);
              setTab("favorites");
            }} />
            <Action id="dial" label={t("action.redial")} icon="connect-redial"
              disabled={!canDial} run={({ record }) => {
                if (record) onDial(String(String(record.direction).toLowerCase() === "incoming" ? record.caller : record.called));
              }} />
          </Form>
        </ResourceList>
      </Tabs.Panel>
      <Tabs.Panel value="favorites" className="min-h-80">
        {favoriteId !== undefined ? <Button variant="ghost" size="sm" onClick={() => setFavoriteId(undefined)}>
          {t("phone.backToFavorites")}
        </Button> : null}
        <ResourceList resource="connect.FavoriteNumber" scope="local" placement="inline" presentation="embedded"
          recordId={favoriteId} creating={favoriteId === null} onSelect={setFavoriteId}
          onClose={() => setFavoriteId(undefined)} pageSize={10} createDefaults={{ number: favoriteNumber ?? number }}>
          <List>
            <Column field="name" />
            <Column field="number" interactive render={(row) => (
              <Button variant="ghost" size="sm" disabled={!canDial}
                aria-label={`${t("phone.call")} ${row.name}`}
                onClick={(event) => { event.stopPropagation(); onDial(String(row.number)); }}>
                <Glyph name="connect-redial" decorative className="size-4" />
                {String(row.number)}
              </Button>
            )} />
          </List>
          <Form>
            <Field name="name" />
            <Field name="number" />
            <Action id="dial" label={t("phone.call")} icon="connect-redial"
              disabled={!canDial} run={({ record }) => {
                if (record) onDial(String(record.number));
              }} />
          </Form>
        </ResourceList>
      </Tabs.Panel>
    </Tabs>
  );
}

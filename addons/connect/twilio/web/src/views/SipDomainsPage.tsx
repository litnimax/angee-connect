import * as React from "react";
import { Column, Field, Form, Group, List, ResourceList } from "@angee/ui";

import { useTwilioT } from "../i18n";

const SIP_DOMAIN_MODEL = "twilio.SipDomain";

/**
 * SIP domains — the `twilio.SipDomain` surface. Domains are imported by the
 * account sync (insert-disabled), so this page lists and inspects the vendor
 * facts read-only.
 */
export function SipDomainsPage(): React.ReactElement {
  const t = useTwilioT();
  return (
    <ResourceList resource={SIP_DOMAIN_MODEL} placement="inline" routed hideCreate>
      <List resource={SIP_DOMAIN_MODEL}>
        <Column field="subdomain" header={t("col.subdomain")} />
        <Column field="friendly_name" header={t("col.friendlyName")} />
        <Column field="sip_registration" header={t("col.sipRegistration")} />
        <Column field="account" header={t("col.account")} />
        <Column field="updated_at" />
      </List>
      <Form resource={SIP_DOMAIN_MODEL}>
        <Group label={t("form.details")} columns={2}>
          <Field name="subdomain" readOnly />
          <Field name="friendly_name" readOnly />
          <Field name="sip_registration" readOnly />
          <Field name="account" readOnly />
        </Group>
      </Form>
    </ResourceList>
  );
}

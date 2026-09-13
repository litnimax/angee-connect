import { graphql } from "@angee/gql/console";

// Account connection is the one authored typed-args verb this fragment fires
// itself: `connect_twilio_account` verifies the credentials against Twilio
// before persisting and returns the created account node (no in-band
// envelope), so the connect dialog synthesizes its own `ok` outcome and lets a
// thrown verification failure surface as the dialog's form-level error. The
// single-id vendor verbs (`sync_twilio_account`, `validate_twilio_caller_id`)
// ride the framework's derived `useRecordActionMutation` — no authored
// document (see AccountsPage / CallerIdsPage).

export const ConnectTwilioAccountDocument = graphql(`
  mutation ConnectTwilioAccount(
    $name: String!
    $accountSid: String!
    $authToken: String!
    $webhookBaseUrl: String!
  ) {
    connect_twilio_account(
      name: $name
      account_sid: $accountSid
      auth_token: $authToken
      webhook_base_url: $webhookBaseUrl
    ) {
      id
      lifecycle
      runtime_status
    }
  }
`);

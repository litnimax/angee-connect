import { graphql } from "@angee/gql/console";

export const PhoneCallDocument = graphql(`
  query PhoneCall($externalId: String!) {
    call_legs(where: { external_id: { _eq: $externalId } }, limit: 1) {
      call { id }
    }
  }
`);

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
    $apiKeySid: String!
    $apiKeySecret: String!
  ) {
    connect_twilio_account(
      name: $name
      account_sid: $accountSid
      auth_token: $authToken
      webhook_base_url: $webhookBaseUrl
      api_key_sid: $apiKeySid
      api_key_secret: $apiKeySecret
    ) {
      id
      lifecycle
      runtime_status
    }
  }
`);

// The web phone's token mint: always the session user's own identity (the
// server refuses anything else), so the mutation takes no arguments and the
// phone engine re-fires it on `tokenWillExpire`.
export const TwilioClientTokenDocument = graphql(`
  mutation TwilioClientToken {
    twilio_client_token {
      token
      identity
      edge
      record_calls
    }
  }
`);

export const ConfigureTwilioVoiceDocument = graphql(`
  mutation ConfigureTwilioVoice($id: ID!, $webhookBaseUrl: String!, $apiKeySid: String!, $apiKeySecret: String!) {
    configure_twilio_voice(id: $id, webhook_base_url: $webhookBaseUrl, api_key_sid: $apiKeySid, api_key_secret: $apiKeySecret) {
      ok
      message
      validation_errors
    }
  }
`);

import { graphql } from "@angee/gql/console";

export const ConnectSettingsDocument = graphql(`
  query ConnectSettings {
    current_connect_settings { id }
  }
`);

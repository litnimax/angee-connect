import { fileURLToPath } from "node:url";
import { defineAngeeWebVitestConfig, gqlAliasFor } from "@angee/app/vitest";

// Workspace-slot addon: it resolves `@angee/gql/<schema>` against the composed
// stack's `runtime/gql` (the same alias `addons/connect/tsconfig.base.json`
// declares), reached seven levels up from this web package. The shared web
// defaults come from `@angee/app/vitest` by package name so they resolve
// against an editable checkout or an installed wheel alike.
export default defineAngeeWebVitestConfig({
  gqlAlias: gqlAliasFor(
    fileURLToPath(new URL("../../../../../../../runtime/gql/", import.meta.url)),
  ),
});

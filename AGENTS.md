# AGENTS.md

This repository is **a set of Angee addons** (`addons/connect/*`), their
functional specs (`specs/`) and cross-addon suites (`tests/`). It is **not** a
stack root and not a Django project: there is no `angee.yaml`, `settings.yaml`,
`manage.py`, root `pyproject.toml` or JS workspace here, and none should be added.
Each addon owns its own `pyproject.toml`.

## How it is consumed

A stack declares this repository as a git source and materialises it as a
workspace slot (for example `workspaces/src/angee-connect`). The stack's own
Python environment installs the individual addon distributions from
`<slot>/addons/connect/<name>`; its `settings.yaml` enables the `connect.*`
roots it wants in `INSTALLED_APPS`. Native distribution requirements and
`angee.addons` entry points own discovery and activation. Its
`pnpm-workspace.yaml` globs `<slot>/addons/connect/*/web`. Composition,
dependencies, migrations, schema and codegen all run from that stack root,
never from here.

## Rules

- Do not run `angee init`, `pnpm install` or `uv sync` inside this checkout.
- Each addon is an Angee 3 distribution: `pyproject.toml` owns native package
  metadata and dependencies, `[tool.angee.<capability>]` owns capability facts,
  and Hatch generates its `angee.addons` entry point. Keep implementation with
  its owner and follow the framework
  constitution in the `angee` checkout's `AGENTS.md`.
- Run tests from the owning stack root with its database configured. Use the
  native Angee pytest fixtures and importlib namespace collection; the full
  invocation is in README's Developing section.
- Web packages under `addons/connect/*/web` extend
  `addons/connect/tsconfig.base.json`, which resolves `@angee/gql/*` against the
  consuming stack's `runtime/gql` (five levels above that file when this repo is
  a slot). Never point them at a host package inside this repository; there is
  none.
- Specs in `specs/` are what the agents build from; keep them current with the
  addon they describe.
- Provider vocabulary stays in its provider addon. `connect.base` is
  provider-agnostic: it never imports a vendor SDK and never names a vendor
  concept (SIDs, TwiML, …). Provider addons contribute through the declared
  seams (`extends` donors on `connect.VoiceUser`, the originate/messaging
  provider registries, webhook `urls.py`, `integrate` children).

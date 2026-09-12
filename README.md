# angee-connect — voice and messaging for Angee

**angee-connect** brings telephony to the [Angee](https://github.com/ang-ee/angee-django)
framework: a provider-agnostic call ledger (calls, legs, recordings,
transcription) plus provider addons that connect it to real telephony vendors.
It is a clean-room functional port of the Oduist Connect platform for Odoo onto
Angee's own primitives — free and open, with no license enforcement of any kind.

- **Provider-agnostic core.** `connect.base` owns the shared call ledger
  (`connect.Call`, `connect.CallLeg`, `connect.Recording`), the per-agent voice
  profile (`connect.VoiceUser`), recording transcription and call summaries, and
  the provider dispatch seams. It never imports a vendor SDK.
- **Providers are addons.** `connect.twilio` owns everything Twilio: the
  `integrate` connection with credentials, numbers, extensions, call flows,
  outgoing caller IDs, SIP domains, TwiML rendering, webhooks, and SMS/WhatsApp
  messaging. Other providers (FreeSWITCH, Asterisk, Telnyx, …) follow the same
  shape side by side.
- **One substrate, three interfaces.** Every record is a React UI for humans, a
  typed GraphQL API for systems, and a permission-scoped MCP tool for agents —
  inherited from Angee, not built here.

Status: alpha, building in the open. See `specs/` for the port plan and the
per-addon functional specifications.

## How it is put together

angee-connect is **a set of Angee addons, not a stack**. A stack declares this
repository as a git source and materialises it as a workspace slot; the stack's
`settings.yaml` lists `<slot>/addons` in `ANGEE_ADDON_DIRS` and enables the
`connect.*` addons it wants in `INSTALLED_APPS`, and its `pnpm-workspace.yaml`
globs `<slot>/addons/connect/*/web`. Composition, dependencies, migrations,
schema generation and web codegen all run from that stack root.

Angee's base addons supply the substrate: identity and REBAC (`iam`), contacts
and phone-number normalization (`parties`), files (`storage`), connectors and
credentials (`integrate`), messaging and chatter (`messaging`), background jobs
(`angee.jobs`), and the inference catalogue (`agents`).

```
angee-connect/
├── addons/connect/   # the connect addons (table below), each with its addon.toml
├── specs/            # functional specifications reconstructed for Angee
├── tests/            # cross-addon suites
├── AGENTS.md         # rules for agents working in this checkout
└── README.md
```

## Addons

| Addon | What it does | Depends on (connect) |
|-------|--------------|----------------------|
| [`connect.base`](addons/connect/base/) | Provider-agnostic call ledger: calls, legs, recordings, transcription and summaries, voice-user profiles, provider dispatch | — |
| [`connect.twilio`](addons/connect/twilio/) | Twilio provider: credentials via `integrate`, numbers, extensions, call flows, caller IDs, SIP domains, TwiML, webhooks, SMS/WhatsApp | base |

Enable them from the consuming stack's `settings.yaml`:

```yaml
INSTALLED_APPS:
  # … Angee base addons rendered by the template …
  - connect.base
  - connect.twilio
```

Then rebuild and migrate from the stack root (`uv run manage.py angee build`,
`makemigrations`, `migrate`, `rebac sync`, `resources load`) and open the
console.

## Developing

Work happens from the stack that consumes this repository. Never run
`angee init`, `pnpm install` or `uv sync` inside this checkout; the stack owns
the environment. See [AGENTS.md](AGENTS.md).

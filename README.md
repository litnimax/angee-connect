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
repository as a git source and materialises it as a workspace slot. Each addon
is an Angee 3 Python distribution with native requirements and a generated
`angee.addons` entry point. The stack installs these distributions, enables its
`connect.*` roots in `INSTALLED_APPS`, and globs `<slot>/addons/connect/*/web`
in `pnpm-workspace.yaml`. Composition, dependencies, migrations, schema
generation and web codegen all run from that stack root.

Angee's base addons supply the substrate: identity and REBAC (`iam`), contacts
and phone-number normalization (`parties`), files (`storage`), connectors and
credentials (`integrate`), messaging and chatter (`messaging`), background jobs
(`angee.jobs`), and the inference catalogue (`agents`).

```
angee-connect/
├── addons/connect/   # the connect addons (table below), each with its pyproject.toml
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

Connect requires Python 3.14+ and Angee 3 (`>=3,<4`). Add the distributions to
the consuming stack's `pyproject.toml`, alongside its existing dependencies
and source declarations (paths below assume the slot is `workspaces/src/angee-connect`):

```toml
[project]
# Keep the stack's existing name, version and dependencies.
dependencies = ["angee[postgres]>=3,<4", "connect-base>=1,<2", "connect-twilio>=1,<2"]

[tool.uv.sources]
connect-base = { path = "workspaces/src/angee-connect/addons/connect/base", editable = true }
connect-twilio = { path = "workspaces/src/angee-connect/addons/connect/twilio", editable = true }
```

`connect-twilio` requires `connect-base`; the source checkout installation also
lists `connect-base` directly so uv applies the stack's local source override.
Native package requirements activate the framework dependencies. A provider-free
installation can require only `connect-base>=1,<2` instead.

Enable the provider from the consuming stack's `settings.yaml`:

```yaml
INSTALLED_APPS:
  # … framework roots rendered by the Angee 3 template …
  - connect.twilio
```

Add the slot's web fragments to the stack's `pnpm-workspace.yaml`:

```yaml
packages:
  # Keep the stack's existing package globs.
  - "workspaces/src/angee-connect/addons/connect/*/web"
```

Resolve dependencies through the stack's dependency job, then run composition
and provisioning from the stack root:

```sh
uv run --no-sync python manage.py compose
uv run --no-sync python manage.py makemigrations connect twilio
uv run --no-sync python manage.py provision
uv run --no-sync python manage.py check
```

The stack owns and commits the generated migrations under `runtime/`; review
them before provisioning an existing database. Run its web codegen after
composition, before frontend checks. Connect does not use `ANGEE_ADDON_DIRS`
or an addon dependency bootstrap group.

### Upgrading an existing installation

Update the consuming stack to the Angee 3 template first, replace its Connect
source-directory discovery with the package sources above, and remove the old
generated addon dependency group. The Django app labels, model names, public
sqids and Twilio credential field names stay stable.

Angee 3 uses database primary keys for REBAC identities. Before switching a
live database, the stack must migrate its stored Connect `participant` tuples
from call/user sqids to primary keys, together with Angee's identity migration.
Resyncing the Zed schema alone cannot convert these grants. Voice-profile
access is derived directly from its `user` field; its Zed relation is now
`user`. Author and review data migrations in the consuming stack; never copy
a fresh runtime over an existing installation's migration history.

For previously sent outgoing SMS/WhatsApp messages, migrate the provider SID
from `metadata.twilio_sid` to `messaging.Message.external_id` in the same stack
upgrade. Angee 3's delivery owner now settles that identity itself; status
callbacks match it within the verified account's credential.

## Developing

Work happens from the stack that consumes this repository. Never run
`angee init`, `pnpm install` or `uv sync` inside this checkout; the stack owns
the environment. See [AGENTS.md](AGENTS.md).

After composition and provisioning, run the addon tests from that stack root
with its settings and database configured:

```sh
uv run --no-sync pytest -p django -p angee.base.testing.fixtures \
  -p angee.provenance.testing.fixtures --import-mode=importlib \
  -o consider_namespace_packages=true \
  workspaces/src/angee-connect/addons/connect/base/tests.py \
  workspaces/src/angee-connect/addons/connect/twilio/tests.py -q
```

### Browser E2E

Add the slot's `tests/e2e` package to the consuming stack's
`pnpm-workspace.yaml`, resolve its lockfile from that stack root, and apply the
dependency job. The suite uses the framework's `@angee/e2e` harness and the
stack's real console; it never creates a project inside this repository.

For a Twilio development setup, use **Connect account** in Twilio > Accounts,
then **Configure voice** on the saved account. Set a public HTTPS webhook
origin and a real `SK...` API key pair (an Auth Token is not an API key).
Run **Provision voice application**, then **Sync**. The owned number appears
in Numbers and Caller IDs. Create a Voice User for the signed-in user, select
Twilio, choose that caller ID, set an alphanumeric Twilio username, and enable
Web phone. A SIP domain is required only for a SIP endpoint. Create an extension
for that profile and a Call Flow with a choice routing to the extension; select
the flow on the imported Number's routing form.

Run from the stack root, supplying the password through your environment or
secret manager:

```sh
E2E_BASE_URL=http://localhost:5210 E2E_TWILIO_NUMBER=+12515721615 \
  pnpm --config.verify-deps-before-run=false --filter @connect/e2e run test:e2e
```

`E2E_ADMIN_PASSWORD` is required; `E2E_ADMIN_USERNAME` defaults to `admin`.
The configured account name defaults to `Twilio E2E` and is overridable with
`E2E_TWILIO_ACCOUNT_NAME`. Ordinary runs do not dial. One billable browser-phone
call requires `E2E_LIVE_CALL=1` and `E2E_CALL_TO`; select `tests/live-call.spec.ts`
explicitly. The live test has no retries and hangs up in its cleanup. Browser
screenshots are written to `.context/e2e/test-results`, and auth state is ignored.
To update a development tunnel through the UI and re-provision callbacks, set
`E2E_TWILIO_WEBHOOK_ORIGIN` and select `tests/voice-setup.spec.ts`. Existing
encrypted API keys are retained.

### Phone workspace and call analysis

The phone drawer includes call history, editable human call notes and personal
favorite numbers. The keypad can be expanded for dialing or in-call DTMF.
Notes stay independent of the generated transcript and summary.

Optional [`connect.agents`](specs/connect_agents.md) runs recorded-call analysis
using Angee's existing inference providers and integration credentials. Install
`connect-agents` from `addons/connect/agents`, enable `connect.agents` in the
consuming stack, and configure the provider/model public IDs described in the
spec. Store the API key in **Integrations**, attached to the inference provider.
No separate Connect API key is needed. **Analyze recording** queues an existing
call or retries failed processing; future recordings use the background queue.

**Connect > Connect Settings** offers `enable_transcription`, `enable_summary`
(both on by default) and `summary_prompt`, initially
`Summarize the call in speaker's language`. These switches control automatic
processing; a summary obtains a transcript when needed. **Make summary** on a
recording explicitly queues analysis even with automation off and reuses an
existing transcript. The recording form includes the audio player, queue status
and processing errors. New recordings dispatch after commit, with the two-minute
periodic task as a recovery drain.

After upgrading, compose and generate the consuming stack's migration for
`ConnectSettings` and `Recording.summary_pending`, then provision and run web
codegen. The consuming stack's frontend proxy/ingress must forward only
`/connect/recordings/<sqid>/audio` to Django, preserving session cookies, while
leaving Connect page routes with the SPA. For Vite, add a regex proxy key
`^/connect/recordings/[^/]+/audio$` targeting the same Django URL as `/graphql/`.

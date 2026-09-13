# connect.base — provider-agnostic telephony core

Clean-room functional port of the Oduist Connect core module (Odoo 19,
`connect`) onto Angee. Behaviour and data shapes are paraphrased; no source
files are reproduced. Everything license/subscription-related in the source is
**dropped**: these are free addons with no enforcement, banner, trial clock, or
license server client.

The guiding rule is Angee's: *find the owner of every fact*. The source module
carried its own message ledger, cron table, websocket bus, settings singleton,
config-parameter store, phone normalization and attachment store because Odoo
made it own them. Angee already owns most of those concerns, so the port is
much smaller than the source:

| Source concern | Angee owner (composed, not rebuilt) |
|---|---|
| SMS/MMS/WhatsApp message ledger (`connect.message`) | **`angee.messaging`** — `Message`/`Thread`/`Part` with `Message.objects.ingest` (inbound) and `Message.deliver()` → `ChannelBackend.deliver` (outbound). Providers contribute a messaging `ChannelBackend`; there is no telephony-owned message model. |
| Chatter on calls/recordings (`mail.thread`) | `angee.messaging` `ThreadedModelMixin` + chatter surfaces |
| Contact by number, E.164 normalization | `angee.parties` — `Handle` (locked `phonenumbers`), `PartyHandle` suggestion pipeline |
| Provider credentials + connection lifecycle | `angee.integrate` — `Integration`/`Bridge`/`Credential` (Fernet-encrypted material) |
| Crons (`ir.cron`) | `angee.jobs` (Celery) — `tasks.py` + `CELERY_BEAT_SCHEDULE:append` autoconfig |
| Websocket bus (`bus.bus` notify / reload_view) | `angee.graphql` subscriptions — `changes(Model, field=…)` per-model change feeds |
| Settings singleton + `ir.config_parameter` | project `settings.yaml` + addon `autoconfig.py`; per-connection facts live on the provider's `Integration` row `config` |
| Recording audio storage (`ir.attachment` binary) | `angee.storage` `File` (provider downloads that need API auth store the file; public URLs stay by reference) |
| Odoo security groups + record rules | REBAC `permissions.zed` (fail-closed, row-scoped) |
| Working schedules (`resource.calendar` engine) | **deferred** — compose `angee.scheduling` + the FullCalendar view primitive in a follow-up; no hand-rolled availability engine in v1 |

What is genuinely new — the capability with no Angee owner — is the **call
ledger** and the **provider dispatch seams**. That is what `connect.base` owns.

## Addon identity

- Addon `connect.base`, Django label `connect` (an `apps.py` sets
  `label = "connect"`, mirroring `arp.base` → `arp`).
- `depends_on = ["angee.iam", "angee.parties", "angee.messaging",
  "angee.integrate", "angee.storage"]`.
- No vendor SDK, no vendor vocabulary (SIDs, TwiML, …) anywhere in this addon.

## Models

### `connect.Call` — one logical call

`runtime = True`; `SqidMixin` (`call_`), `AuditMixin`, `ThreadedModelMixin`.

Fields: `partner` (FK `parties.Party`, null), `caller` / `called` (raw numbers
or URIs as first observed), `direction` (`StateField`:
`incoming`/`outgoing`/`internal`), `medium` (`StateField`:
`phone`/`whatsapp` — the source's `call_type`, renamed: the GraphQL node for
`Call` already owns the `CallType` name, and "medium" names the fact
precisely), `status` (`StateField` over the normalized `CallStatus`
vocabulary; the terminal set is owned by the model), `duration` (seconds),
`caller_voice_user` /
`answered_voice_user` (FK `connect.VoiceUser`), `called_voice_users` (M2M),
`voicemail_url` + `voicemail_duration`, `transcript` (text), `summary` (text),
`has_error` / `error_code` / `error_message`.

Behavior (the Odoo `process_call_event` state machine, reconstructed on the
manager):

- `CallManager.record_leg_event(leg, error_data=None)` — called by provider
  addons after `CallLegManager.record_event`. Creates the call from the first
  leg (deriving `direction`), attaches secondary legs to the parent leg's call
  (marking `internal` when both sides resolve to voice users), keeps `status`
  from the newest leg and `duration` from the first leg, fixes up `called` on
  click-to-call parents from the child leg's real destination, accumulates
  called users, stamps the answering user on completion, backfills `partner`,
  applies error data, and posts the call-log chatter note once every leg is
  terminal. Elevated (`system_context`) and atomic; webhook callers preflight
  nothing — the webhook identity is a service principal.
- `Call.log_to_partner()` — posts the human-readable call note on the
  partner's chatter thread (missed incoming calls also notify dialed users who
  opted into `missed_calls_notify`). Summary registration mirrors the same
  path when a `summary` lands.
- `Call.redial()` — delegates to the originate dispatch (below).
- Live updates: the console subscribes through the standard
  `changes(Call, field="callChanged")` feed; no bespoke bus.

### `connect.CallLeg` — one provider leg of a call

`runtime = True`; `SqidMixin` (`leg_`), `AuditMixin`.

Fields: `call` (FK), `external_id` (provider leg id, unique per provider
account), `parent_leg` (self-FK) + `parent_external_id`, `partner` (FK
`parties.Party`), `caller` / `called` / `to` (raw values), `technical_direction`
(`StateField`: `inbound`/`outbound_api`/`outbound_dial`), `status`, `duration`,
`call_type`, `caller_voice_user` / `called_voice_user` (FKs),
`caller_number` / `called_number` (normalized, denormalized on write),
recording-control runtime state (`recording_state` `StateField`:
`off`/`starting`/`on`/`stopping`/`error`, `recording_control_ref`,
`recording_control_error`).

Behavior:

- `CallLegManager.record_event(event: LegEvent)` — the **generic inbound
  contract**. Providers map their webhook payload into a neutral `LegEvent`
  dataclass (`external_id` required; `caller`, `called`, `to`,
  `technical_direction`, `status`, `duration`, `call_type`,
  `parent_external_id`, explicit voice-user hints) and call this single
  idempotent upsert. Two overwrite guards from the source survive verbatim in
  intent: a later transport-level `sip:`/`client:` URI never replaces a real
  dialed destination, and `call_type` never downgrades `whatsapp → phone`.
- Number parsing (`E.164`, `whatsapp:` prefix, `sip:`/`client:` URIs) lives on
  the leg model; URI→user resolution goes through the provider seam
  (`TelephonyBackend.user_for_uri`), and number→partner resolution through
  `parties` handle matching.
- Softphone recording control verbs (`recording_state` /
  `start_recording` / `stop_recording`) dispatch to the owning provider
  backend; participants-or-admin access is enforced on the model.

### `connect.Recording` — call audio + analysis

`runtime = True`; `SqidMixin` (`rec_`), `AuditMixin`.

Fields: `call` (FK), `leg` (FK), `external_id`, `media_url` (provider URL) or
`file` (FK `storage.File` for providers whose media needs API auth),
`duration`, `started_at`, `status`, `source`, `transcript`, `summary`,
`transcription_pending` / `transcription_error`.

Behavior:

- `RecordingManager.register(...)` — provider addons create recordings through
  the manager; when transcription is enabled the row is flagged
  `transcription_pending` and drained by the `connect.transcribe_recordings`
  beat task (never inline in the webhook request).
- `Recording.set_analysis(transcript, summary)` — syncs the durable copy up to
  the call; deleting a recording preserves the call's analysis.
- Media access: the authenticated proxy view
  (`connect/recordings/<sqid>/audio`) authorizes the recording read through
  REBAC, asks the registered backends for host-scoped credentials
  (`TelephonyBackend.media_auth`), and streams through the framework's
  SSRF-pinned `integrate.http.HttpClient`. Serving a stored `storage.File`
  is staged with the providers that need it.
- Transcription/summary **implementations are a seam, not a v1 feature**:
  `TranscriptionBackend` is an `ImplClassField` registry
  (`CONNECT_TRANSCRIPTION_BACKEND_CLASSES`) with a `none` null impl. An OpenAI
  Whisper impl composes the `agents` inference catalogue's credentials in a
  follow-up addon; `connect.base` never stores an API key of its own.

### `connect.VoiceUser` — per-agent voice profile

`runtime = True`; `SqidMixin` (`vus_`), `AuditMixin`. One-to-one with
`iam` user (`user` FK, unique).

Fields: `record_calls` (default True), `voicemail_enabled`,
`voicemail_prompt` (template text), `missed_calls_notify`,
`greeting_message`, `language` (BCP-47 TTS locale, default `en-US`), `voice`
(provider TTS voice name), `active`, and `originate_backend` — an
`ImplClassField(base_class=TelephonyBackend,
registry_setting="CONNECT_TELEPHONY_BACKEND_CLASSES", default="none")` that
selects which provider handles this user's click-to-call. `connect.base`
registers the `none` null backend so the registry is never empty; each
provider addon contributes its key through a one-line `autoconfig.py`.

Provider extension fields (extension numbers, SIP flags, domains, caller IDs)
are **not** core fields: provider addons contribute them with
`extends = "connect.VoiceUser"` same-row donors, exactly like
`ChannelWebform` extends `messaging.Channel`. Cross-provider lookups
(`get_by_extension`, `get_by_uri`) iterate the registered backends'
declarations instead of a hardcoded field list.

## Provider seam — `connect/backends.py`

`class TelephonyBackend(ImplBase)`, `category = "telephony"`. The neutral
contract every provider implements:

- `originate(voice_user, number, *, partner=None, record=None, whatsapp=False)`
  — click-to-call. The core dispatcher resolves the backend from
  `VoiceUser.originate_backend` (explicit choice; a single registered real
  provider is the natural default) and delegates. The `none` impl raises a
  clear validation error.
- `media_auth(media_url)` — credentials for the recording media proxy;
  `None` by default.
- `user_for_uri(uri)` — resolve a `sip:`/`client:` URI to a `VoiceUser`;
  empty by default.
- `extension_number_field` — the donor field on `VoiceUser` holding this
  provider's extension number, if any.
- Recording control hooks (`recording_state` / `start_recording` /
  `stop_recording`) — unsupported by default.

The `LegEvent` dataclass and the two manager verbs
(`CallLegManager.record_event`, `CallManager.record_leg_event`) are the
inbound half of the seam; providers own their webhooks end-to-end (URLs,
signature validation, payload mapping) and only ever call these two verbs.

## Permissions

`permissions.zed`, fail-closed:

- `connect/call`, `connect/callleg`, `connect/recording`: participant-scoped
  read (`caller`/`answered`/`called` voice-user arms via `rebac:field`),
  const-backed `admin`, and a `connect/role:connect_user` role namespace for
  ledger-wide read where the deployment grants it. Webhook writes run elevated
  in manager verbs — there is no "webhook group"; the service identity is an
  `iam` service account.
- `connect/voiceuser`: owner read/write of one's own profile; admin full.

## GraphQL

`schema.py` exposes `hasura_model_resource` surfaces for `Call`, `CallLeg`
(admin), `Recording`, `VoiceUser`, plus authored `ActionResult` verbs:
`originate_call(number, record_id?)`, `redial(call_id)`,
`transfer(call_id, number)` (dispatches to the backend), and the recording
control trio. Subscriptions: `changes(Call)`, `changes(CallLeg)`.

## Dropped from the source (deliberate)

- Everything licensing: the license model, module-status fields, banner,
  trial clock, `check_license` gates (all call sites become the plain path).
- `connect.message` ledger, SMS composer, mail extensions → `angee.messaging`.
- `connect.settings` singleton, `get_param`/`set_param`, protected-field
  masking → settings/autoconfig + `integrate.Credential`.
- `connect.debug` model + vacuum cron → standard logging.
- Health-check endpoint (`/connect/<uid>/`) → deployment owns health.
- `pin_code` on users, favorites, transfer wizard UI, working schedules,
  Twilio-flavoured `get_receive_message_values` → deferred or absorbed by the
  owning Angee surface (favorites/transfer belong to the softphone follow-up).

## Build sequence

1. Models + managers + backends seam + autoconfig (`none` registries).
2. `permissions.zed`, `schema.py`, tasks (`transcribe_recordings` beat stub).
3. Tests: leg-event ingestion (create/update/guards), call assembly state
   machine, direction derivation, partner resolution, dispatch resolution,
   REBAC read scoping (non-admin reader included).
4. Web fragment: Calls / Recordings / Voice Users pages + menu (list/detail
   over the generated resources); softphone is provider-owned and deferred.

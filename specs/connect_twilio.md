# connect.twilio — Twilio provider

Clean-room functional port of the Odoo `connect_twilio` module onto Angee,
composing `connect.base` (call ledger + seams) and the Angee substrate
(`integrate` for the account/credentials, `messaging` for SMS/WhatsApp,
`jobs` for background work). All licensing is dropped.

## Addon identity

- Addon `connect.twilio`, Django label `twilio`.
- Angee 3 distribution `connect-twilio` requires `connect-base` and the framework
  distributions declared in `addons/connect/twilio/pyproject.toml`. Its generated
  `angee.addons` entry point is `connect.twilio`; `twilio>=9` is the official SDK — REST
  client, TwiML builders, webhook `RequestValidator`; the vendor-SDK
  precedent is `slack-sdk`.

## The account — `twilio.TwilioAccount`

The Odoo source kept Twilio credentials on the settings singleton; the Angee
owner for a vendor connection is `integrate.Integration`. `TwilioAccount` is
an MTI child (`inherits="integrate.Integration"`)
composing `integrate.Bridge`:

- Credential: `integrate.Credential` kind `basic_auth`
  (username = Account SID, password = Auth Token; Fernet at rest). The
  connect flow probes the API outside the transaction, then creates the
  credential + account atomically (`create_twilio_account` mutation, the
  Slack/IMAP connect-flow shape).
- Config (`Bridge.config`, validated by the backend's pydantic
  `config_model`): `region` (`us1`/`ie1`/`au1`), `edge`, `auto_sync`,
  `verify_requests` (signature validation switch, default on),
  `webhook_base_url` (the public URL Twilio calls back on).
- `backend_class` — `ImplClassField` over
  `CONNECT_TWILIO_BACKEND_CLASSES` (single `twilio` key; the registry shape
  keeps the impl swappable in tests).
- `Bridge.sync()` reconciles numbers, outgoing caller IDs and SIP domains,
  driven by the poll scheduler or the console Sync action. The account uses
  `IntegrationManager` so the scheduler retains concrete-kind and due-work
  scopes. Voice application
  provisioning is an explicit idempotent account action.
- Inbound webhooks ride the `Bridge.verify_webhook` / `dispatch_inbound`
  seam: the addon's `urls.py` views resolve the account, verify the
  `X-Twilio-Signature` (validator over the **form body only** — the source's
  hard-won rule about query-string double-counting survives as a test), and
  dispatch to the owning model verb.

REBAC: `twilio/twilioaccount` derives everything from its integration parent
(the `messaging/channel` four-line pattern); the configuration models below
gate on the account's read/write plus const admin.

## Configuration models (owned here, per ADR-031 in the source)

| Model | Purpose | Key facts |
|---|---|---|
| `twilio.Number` | Inbound DID | `phone_number`, `friendly_name`, `external_id` (SID), destination (`StateField` `user`/`callflow` + matching FK; a raw-TwiML destination is staged with the TwiML-app follow-up), `is_ignored`; webhook URLs pushed to Twilio on sync; `route_call()` renders the destination's TwiML |
| `twilio.Extension` | Internal extension plan | `number` (unique per account), destination (`VoiceUser` / `Callflow`); `render()` delegates to the destination and its save stamps the owner's denormalized `twilio_extension_number` |
| `twilio.Callflow` + `twilio.CallflowChoice` | IVR | prompt/say fields, `language`/`voice`, gather config (input type, timeout, digits, hints), choices (digits/speech → extension), `ring_users`, voicemail fallback; `render()` emits `<Gather>`/`<Say>`/`<Dial>`; `gather_action()` routes DTMF/speech input |
| `twilio.OutgoingCallerId` | Outbound caller IDs | `number` (E.164, unique), `kind` (`verified` / `owned_number`), `status`, `is_default` (single default; verified-only for caller-id kind), Twilio validation flow (US1 only) + status webhook; sync covers both Twilio lists |
| Voice application on `twilio.TwilioAccount` | Voice SDK outgoing routing | `voice_app_external_id` stores the SDK application SID; provisioning creates or updates the application callbacks without a parallel application table. The source's `twipy` (exec of stored Python) is **dropped deliberately** — arbitrary server-side exec is not a portable contract; `model_method` routing becomes ordinary view dispatch |
| `twilio.SipDomain` | SIP domain | imported by sync (subdomain, SID) so registered endpoints route and client identities resolve; `route_call()` dials extensions or external numbers with the calling agent's caller ID. Domain/credential **provisioning** against Twilio is a staged follow-up |
| Ring order per user | — no table | The order derives from the `VoiceUser` donor fields (client/sip priorities, voicemail last) and the `<Dial action>` URL carries the walk position (`?step=N`), so there is no step table and no per-call walk state — one mechanism for the ledger and pre-ledger paths alike |

`VoiceUser` gains Twilio fields through an `extends="connect.VoiceUser"`
donor: `twilio_extension` (FK), `twilio_extension_number` (denormalized),
`twilio_caller_id` (FK OutgoingCallerId), SIP/web-phone toggles
(`sip_enabled`, `client_enabled`, priorities, ring timeouts), `username`,
`domain` (FK SipDomain), `whatsapp_sender` (staged). The caller-ID fallback
chain (own caller ID → account default → extension → client identity) is a
`VoiceUser` donor method. A browser phone requires an alphanumeric username;
a SIP endpoint additionally requires a SIP domain. Existing domain-qualified
client identities are preserved, while browser-only profiles use the username.

The Voice User form admits the shared `user` relation at creation and locks it
afterwards. Twilio contributes its endpoint fields through
`connect.VoiceUser#sections` and native GraphQL type extensions; base remains
provider-agnostic. The account UI exposes Configure voice, Provision voice
application and Sync. Configuration accepts only an HTTPS webhook origin,
validates SK API key pairs, preserves the encrypted key when replacement fields
are blank, and never projects the signing secret. Call Flow Choices has its own
menu entry. Imported numbers/SIP domains and ledger records have no New action.

## Voice flows

- **Inbound DID**: Twilio `POST /twilio/voice/<account>` → signature check →
  ledger (`LegEvent` from the mapped params → `record_event` /
  `record_leg_event`) → `Number.route_call()` → destination TwiML.
- **Status callbacks**: `POST /twilio/status/<account>` → map params
  (`CallSid`→`external_id`, `whatsapp:` detection and stripping, the
  `+<exten>` un-prefixing) → the two core verbs; error codes recorded, with
  the source's ignore-list preserved.
- **User dial walk**: `VoiceUser.render()` equivalent on the donor — greeting,
  next `UserCallflowStep` by priority, `<Dial>` with `action` callback;
  advance only on busy/no-answer/failed, stop on answered/terminal parent.
- **Click-to-call**: `TwilioBackend.originate` — resolves destination
  (extension vs external), builds TwiML (`<Dial><Number>` with status
  callbacks, record flags from `record_calls`), `client.calls.create(...)`,
  and pre-creates the outbound-api leg with the facts only the originator
  knows (`call_type`, real destination) — the core's overwrite guards keep
  later webhooks from clobbering them. WhatsApp calling keeps the source's
  asymmetry: the `whatsapp:` identity goes inside the TwiML, never on the
  outer leg's caller ID.
- **Recordings**: `POST /twilio/recording-status/<account>` → API fetch for
  media details → `Recording.objects.register(...)`; voicemail callback
  writes the call's voicemail fields. Runtime recording control (the core
  backend hooks over the Recordings API — live statuses
  `in-progress`/`processing`/`paused`, parent-leg walk for callflow-recorded
  calls) is staged with the softphone, its only caller.

## Messaging (SMS / WhatsApp)

No message models here. The addon contributes
`TwilioMessagingBackend(ChannelBackend)` registered as
`ANGEE_CHANNEL_BACKEND_CLASSES.twilio`:

- A messaging `Channel` row (kind `twilio`) is connected per sending number
  (config: `from_number`, WhatsApp on/off), reusing the account's credential.
- **Outbound**: `Message.deliver()` → `backend.deliver(message)` →
  `client.messages.create(...)` (WhatsApp first when the thread is WhatsApp,
  the `whatsapp:` prefix convention preserved). The backend returns a native
  `DeliveryOutcome`; messaging settles the provider SID as `external_id` under
  its delivery claim. The transport never writes message status or identity.
- **Inbound**: `POST /twilio/sms/<account>` → signature check → map to
  `ParsedMessage` (platform `phone`/`whatsapp`) →
  `Message.objects.ingest([...], channel=...)`. Thread resolution, partner
  handles and chatter are all owned by `messaging`/`parties`. The adapter
  stamps the peer number into the thread's creation metadata (`peer`) — the
  map's namespaced thread key is not the adapter's to decode — and outbound
  delivery reads its recipient from that fact. MMS media download is staged
  (it needs the account credential fetch path).
- **Status**: `POST /twilio/sms-status/<account>` updates the delivered
  message's status by provider `external_id`, scoped to the verified account's
  credential. A callback from another account cannot change it.

WhatsApp senders and content templates (Twilio Content API) are a staged
follow-up on the same account row; they extend the messaging channel config,
not a parallel composer.

## Webhooks — `urls.py`

Mounted by the framework's URL aggregator (addons contribute `urlpatterns`):

| Route | Handler |
|---|---|
| `twilio/voice/<account_sqid>` | inbound call to a DID (ledger + `Number.route_call`) |
| `twilio/domain/<account_sqid>` | outbound call from a SIP endpoint / client (`SipDomain.route_call`) |
| `twilio/status/<account_sqid>` | call status callbacks |
| `twilio/dial-action/<account_sqid>/<voice_user_sqid>?step=N` | `<Dial action>` ring-order walk callback |
| `twilio/gather/<callflow_sqid>` | IVR gather results |
| `twilio/recording-status/<account_sqid>` | recording completed |
| `twilio/vm-status/<account_sqid>` | voicemail recording |
| `twilio/sms/<account_sqid>` | inbound SMS/WhatsApp |
| `twilio/sms-status/<account_sqid>` | delivery status |
| `twilio/callerid-status/<account_sqid>` | caller-ID validation result |

Views are thin: resolve account, `verify_webhook` (RequestValidator over the
POST form body + the account's public URL), then dispatch to the model verb;
TwiML responses come back as `text/xml`. All handler work runs elevated in
manager verbs with `system_context`.

## Deferred (spec'd, not in the first cut)

- The softphone **ships as a v1**: the backend seam (API key pair on the
  account, secret Fernet-encrypted; `twilioClientToken` minting the session
  user's own Voice JWT; `provisionTwilioVoiceApp`; the `twilio/app` webhook
  over the shared `TwilioAccount.route_dialed` core the SIP-domain path also
  delegates to) plus the web fragment — a right-edge console drawer whose
  call state lives in a session phone engine (`web/src/phone/engine.ts`,
  lazy-loading `@twilio/voice-sdk`): dial/keypad, DTMF, mute, accept/reject,
  click-to-call auto-answer, token refresh. Still staged on the phone:
  runtime recording control, ringtone/audio assets, transfer UI, and
  auto-registration on login (the engine registers on the first drawer open —
  which also satisfies the browser's audio-gesture requirement).
- SIP domain CRUD against Twilio + SIP credential lifecycle per user.
- WhatsApp senders, content templates, WhatsApp voice calling; MMS media
  download on inbound messages.
- Call price fetching, transfer verbs, `twipy` (dropped, not deferred).

## Compact browser phone

The handset uses the drawer width, keeps number entry and call controls at the
top, and collapses the optional DTMF keypad. Call history and personal favorite
numbers occupy the remaining space through `@connect/base`'s phone workspace.
Favorites seed their number from the dial field; saved entries and historical
calls offer dialing actions. No outgoing call occurs on selection alone.
The history's Caller and Called cells also show a dial icon beside numeric
phone numbers and extensions. Each icon calls its own cell's number without
opening the record and is disabled while the phone cannot place a call.

The SDK engine publishes its current CallSid (also refreshed on accept), and an
authorized `call_legs` query maps it to a ledger call. The drawer selects that
call for notes/analysis and refreshes while waiting for webhook assembly. A
second click while the SDK is connecting cannot create another outgoing call.
History and favorites stay usable when web-phone configuration is unavailable.

External browser/SIP calls honor the calling Voice User's `record_calls` flag:
`Dial` records both channels from answer and sends the completed-recording
callback to the account's existing recording webhook. With recording disabled,
no recording attributes or callbacks are emitted. This is independent of the
API-originated click-to-call path, whose parent call already owns recording.

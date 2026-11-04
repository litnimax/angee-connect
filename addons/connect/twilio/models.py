"""Twilio provider models: the account bridge and its routing configuration.

``twilio.TwilioAccount`` is the connection — an ``integrate.Integration`` MTI
child composing ``Bridge``, holding the credential (Basic Auth: Account SID +
Auth Token) and the operator config. The routing plan is owned here, per
provider (numbers, extensions, call flows, caller IDs, SIP domains); the
shared ledger stays in ``connect.base`` and only ever receives neutral
:class:`~connect.base.backends.LegEvent`\\s through
:meth:`TwilioAccount.record_call_event`.

TwiML is built with the vendor SDK's own builders — never hand-rolled XML —
and rendered by the model that owns the routing decision (`Number.route_call`,
`Callflow.render`, the voice-user dial walk). The ring-order walk carries its
position in the ``<Dial action>`` URL (``step=N``): Twilio makes every verb
after an actioned ``<Dial>`` unreachable, so exactly one step renders per
request and no per-call walk table is needed.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from angee.base.fields.encrypted import EncryptedField
from angee.base.fields.implementation import ImplClassField
from angee.base.fields.state import StateField
from angee.base.managers import AngeeManager
from angee.base.models.audit import AuditMixin
from angee.base.models.base import AngeeModel
from angee.base.models.identity import SqidMixin
from angee.base.querysets import AngeeQuerySet
from angee.integrate.errors import IntegrationError
from angee.integrate.models import Bridge, IntegrationManager
from connect.base.backends import LegEvent
from connect.base.models import CallMedium, CallStatus
from connect.twilio.backend import TwilioAccountBackend
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.urls import reverse
from django_compose.models import Composable
from rebac import system_context

from twilio.jwt.access_token import AccessToken
from twilio.jwt.access_token.grants import VoiceGrant
from twilio.twiml.voice_response import VoiceResponse

MAX_EXTENSION_LENGTH = 4
"""Dialed values up to this many digits are treated as internal extensions."""

_WIRE_STATUS = {
    "queued": CallStatus.QUEUED,
    "initiated": CallStatus.QUEUED,
    "ringing": CallStatus.RINGING,
    "in-progress": CallStatus.IN_PROGRESS,
    "completed": CallStatus.COMPLETED,
    "busy": CallStatus.BUSY,
    "failed": CallStatus.FAILED,
    "no-answer": CallStatus.NO_ANSWER,
    "canceled": CallStatus.CANCELED,
}

_WIRE_DIRECTION = {
    "inbound": "inbound",
    "outbound-api": "outbound_api",
    "outbound-dial": "outbound_dial",
}

IGNORED_ERROR_CODES = ("32009",)
"""Provider error codes that are transport noise, never a call failure."""

_ADVANCE_DIAL_STATUSES = ("busy", "no-answer", "failed")
"""``DialCallStatus`` values that advance the ring-order walk; an answered leg
that later hung up must end the call, not ring the next device."""


def _say(response: VoiceResponse, text: str, *, language: str = "en-US", voice: str = "") -> None:
    """Speak ``text`` with the provider defaults applied once."""

    response.say(text, language=language or "en-US", voice=voice or "Woman")


class TwilioAccount(Bridge, inherits="integrate.Integration"):
    """One connected Twilio account: credentials, config, sync, and webhooks.

    An ``integrate.Integration`` child (credential / owner / lifecycle from the
    connection substrate) and a ``Bridge`` (the scheduler drives ``run_sync``).
    All vendor API access flows through :attr:`backend`.
    """

    integration_create_mode = "CONNECT"
    integration_kind_label = "Twilio Account"

    backend_class = ImplClassField(
        base_class=TwilioAccountBackend,
        default="twilio",
        create_only=True,
    )
    """Registry key for the account backend (one vendor, one key; the registry
    shape keeps the impl swappable in tests)."""

    api_key_sid = models.CharField(max_length=64, blank=True, default="")
    """Twilio API Key SID used to mint Voice SDK access tokens (web phone)."""
    api_key_secret = EncryptedField(blank=True, default="")
    """The API key's signing secret — Fernet at rest, never on a GraphQL type."""
    voice_app_external_id = models.CharField(max_length=64, blank=True, default="")
    """SID of the provisioned Voice SDK TwiML Application (outgoing web calls)."""

    objects = IntegrationManager()

    class Meta:
        """Django model options for the Twilio account child model."""

        abstract = True
        rebac_resource_type = "twilio/twilioaccount"

    @property
    def backend(self) -> TwilioAccountBackend:
        """Return this account's backend, bound to this row."""

        backend_class = self.get_backend_class_impl()
        return backend_class(self)

    def credential_material(self) -> dict[str, Any]:
        """Return the decrypted credential material (Account SID + Auth Token)."""

        credential = self.credential
        if credential is None:
            raise ValidationError("The Twilio account has no attached credential.")
        return dict(credential.handler.reveal(credential))

    def test_connection(self) -> str:
        """Exercise the account credentials (the Integration test contract)."""

        return self.backend.test_connection()

    def verify_webhook(self, request: Any) -> bool:
        """Validate one inbound webhook request for this account."""

        return self.backend.verify_webhook(request)

    def configure_voice(
        self, *, webhook_base_url: str, api_key_sid: str = "", api_key_secret: str = ""
    ) -> None:
        """Update callback settings and optionally replace the encrypted SDK key."""

        config = self.backend.normalize_config({**self.config, "webhook_base_url": webhook_base_url})
        key_sid, key_secret = self.validate_api_key(api_key_sid, api_key_secret)
        with transaction.atomic():
            self.config = config
            fields = ["config", "updated_at"]
            if key_sid:
                self.api_key_sid, self.api_key_secret = key_sid, key_secret
                fields.extend(["api_key_sid", "api_key_secret"])
            self.save(update_fields=fields)

    @staticmethod
    def validate_api_key(api_key_sid: str, api_key_secret: str) -> tuple[str, str]:
        """Validate a Voice SDK signing key pair without confusing it with Auth Token."""

        sid, secret = api_key_sid.strip(), api_key_secret.strip()
        if bool(sid) != bool(secret):
            raise ValidationError("A Twilio API key needs both its SID and its secret.")
        if sid and (not sid.startswith("SK") or len(sid) != 34):
            raise ValidationError("A Twilio API key SID must start with SK and contain 34 characters.")
        return sid, secret

    def ensure_voice_application(self) -> str:
        """Provision the account's Voice SDK application; return its SID.

        The web phone's outgoing calls execute the application's ``voice_url``
        — this addon's ``twilio/app`` webhook — so provisioning needs the
        public ``webhook_base_url``. Idempotent: an existing application is
        re-pointed, a missing one recreated.
        """

        voice_url = self.backend.webhook_url(reverse("twilio_app", kwargs={"account_sqid": self.sqid}))
        status_url = self.backend.webhook_url(reverse("twilio_status", kwargs={"account_sqid": self.sqid}))
        client = self.backend.client()
        try:
            if self.voice_app_external_id:
                client.applications(self.voice_app_external_id).update(
                    voice_url=voice_url, status_callback=status_url
                )
                return str(self.voice_app_external_id)
            application = client.applications.create(
                friendly_name="Angee Connect",
                voice_url=voice_url,
                status_callback=status_url,
            )
        except Exception as error:  # noqa: BLE001 — vendor text (it carries the SID) stays out of band.
            raise IntegrationError("Twilio refused the voice application provisioning.") from error
        with system_context(reason="connect.twilio.voice_app"):
            self.voice_app_external_id = str(application.sid)
            self.save(update_fields=["voice_app_external_id", "updated_at"])
        return str(self.voice_app_external_id)

    def client_token(self, voice_user: models.Model) -> dict[str, Any]:
        """Mint a Voice SDK access token for ``voice_user``'s web phone.

        Requires the account's API key pair (tokens are never signed with the
        Auth Token) and the user's client identity. The token allows incoming
        calls and, once the voice application is provisioned, outgoing ones.
        """

        if not (self.api_key_sid and self.api_key_secret):
            raise ValidationError("Set the Twilio API key on the account to enable the web phone.")
        identity = voice_user.twilio_client_identity()
        if not voice_user.twilio_client_enabled or not identity:
            raise ValidationError("Enable the Twilio web phone and set a username for this user first.")
        if not self.voice_app_external_id:
            raise ValidationError("Provision the Twilio voice application on the account first.")
        material = self.credential_material()
        token = AccessToken(
            material["username"],
            self.api_key_sid,
            str(self.api_key_secret),
            identity=identity,
            ttl=3600,
        )
        token.add_grant(
            VoiceGrant(
                outgoing_application_sid=self.voice_app_external_id or None,
                incoming_allow=True,
            )
        )
        return {
            "token": token.to_jwt(),
            "identity": identity,
            "edge": self.backend.config().edge,
            "record_calls": bool(voice_user.record_calls),
        }

    def route_dialed(self, dialed: str, params: Any) -> str:
        """Route one agent-dialed value: an extension, or an external number.

        The shared core behind the SIP-domain and Voice-application inbound
        paths: an exact extension wins; a longer number dials out with the
        calling agent's caller ID; anything else ends with a spoken error
        rather than looping back inbound.
        """

        dialed = "".join(ch for ch in (dialed or "") if ch.isdigit() or ch == "+")
        extension_model = self._meta.apps.get_model("twilio", "Extension")
        with system_context(reason="connect.twilio.route_dialed"):
            extension = extension_model._base_manager.filter(account=self, number=dialed).first()
        if extension is not None:
            return extension.render(params)
        if dialed and len(dialed.lstrip("+")) > MAX_EXTENSION_LENGTH:
            caller = str(params.get("Caller", params.get("From", "")) or "")
            calling_user = self._meta.apps.get_model("connect", "VoiceUser").objects.get_by_uri(caller)
            caller_id = calling_user.twilio_caller_id_value(self) if calling_user is not None else ""
            response = VoiceResponse()
            record = "record-from-answer-dual" if calling_user is not None and calling_user.record_calls else None
            dial = response.dial(
                caller_id=caller_id or None,
                record=record,
                recording_status_callback=self.backend.webhook_url(
                    reverse("twilio_recording_status", kwargs={"account_sqid": self.sqid})
                ) if record else None,
                recording_status_callback_event="completed" if record else None,
            )
            dial.number(
                f"+{dialed.lstrip('+')}",
                status_callback=self.backend.webhook_url(
                    reverse("twilio_status", kwargs={"account_sqid": self.sqid})
                ),
                status_callback_event="initiated ringing answered completed",
            )
            return str(response)
        response = VoiceResponse()
        _say(response, "Extension not found. Goodbye!")
        response.hangup()
        return str(response)

    def sync(self) -> int:
        """Reconcile Twilio state: numbers, caller IDs, and SIP domains."""

        client = self.backend.client()
        apps_registry = self._meta.apps
        landed = apps_registry.get_model("twilio", "Number").objects.sync_from_twilio(self, client)
        landed += apps_registry.get_model("twilio", "OutgoingCallerId").objects.sync_from_twilio(self, client)
        landed += apps_registry.get_model("twilio", "SipDomain").objects.sync_from_twilio(self, client)
        return landed

    # ------------------------------------------------------------------
    # Inbound event mapping — the only writer of the shared ledger.
    # ------------------------------------------------------------------

    def leg_event_from_params(self, params: Any) -> LegEvent:
        """Map Twilio call-status form parameters onto the neutral leg event.

        Vendor wire values are translated here and never enter the ledger:
        statuses through the closed map, direction tokens likewise, and a
        ``whatsapp:`` prefix on any endpoint upgrades the medium.
        """

        caller = str(params.get("Caller", params.get("From", "")) or "")
        called = str(params.get("Called", params.get("To", "")) or "")
        to = str(params.get("To", "") or "")
        medium = ""
        if any(value.startswith("whatsapp:") for value in (caller, called, to)):
            medium = CallMedium.WHATSAPP
        duration = params.get("CallDuration")
        return LegEvent(
            external_id=str(params.get("CallSid", "") or ""),
            caller=caller,
            called=called,
            to=to,
            technical_direction=_WIRE_DIRECTION.get(str(params.get("Direction", "") or ""), ""),
            status=_WIRE_STATUS.get(str(params.get("CallStatus", "") or ""), ""),
            duration=int(duration) if duration not in (None, "") else None,
            medium=medium,
            parent_external_id=str(params.get("ParentCallSid", "") or ""),
        )

    def record_call_event(self, params: Any) -> models.Model:
        """Record one call-status callback into the shared ledger."""

        apps_registry = self._meta.apps
        leg = apps_registry.get_model("connect", "CallLeg").objects.record_event(
            self, self.leg_event_from_params(params)
        )
        error_data = None
        code = str(params.get("ErrorCode", "") or "")
        if code and code not in IGNORED_ERROR_CODES:
            error_data = {"code": code, "message": str(params.get("ErrorMessage", "") or "")}
        return apps_registry.get_model("connect", "Call").objects.record_leg_event(leg, error_data=error_data)

    def record_recording_event(self, params: Any) -> models.Model | None:
        """Record one recording-status callback, enriching from the API."""

        external_id = str(params.get("RecordingSid", "") or "")
        call_sid = str(params.get("CallSid", "") or "")
        if not external_id:
            return None
        apps_registry = self._meta.apps
        with system_context(reason="connect.twilio.recording"):
            leg = (
                apps_registry.get_model("connect", "CallLeg")
                ._base_manager.filter(account=self, external_id=call_sid)
                .select_related("call")
                .first()
            )
            call = leg.call if leg is not None else None
        media_url = ""
        duration = params.get("RecordingDuration")
        try:
            fetched = self.backend.client().recordings(external_id).fetch()
            media_url = str(getattr(fetched, "media_url", "") or "")
            duration = getattr(fetched, "duration", duration)
        except Exception:  # noqa: BLE001 — the webhook facts alone still make a valid row.
            pass
        return apps_registry.get_model("connect", "Recording").objects.register(
            call=call,
            leg=leg,
            external_id=external_id,
            media_url=media_url,
            duration=int(duration) if duration not in (None, "") else 0,
            status=str(params.get("RecordingStatus", "") or ""),
            source="twilio",
        )

    def record_voicemail_event(self, params: Any) -> None:
        """Store a finished voicemail recording on its call."""

        call_sid = str(params.get("CallSid", "") or "")
        url = str(params.get("RecordingUrl", "") or "")
        duration = params.get("RecordingDuration")
        with system_context(reason="connect.twilio.voicemail"):
            leg = (
                self._meta.apps.get_model("connect", "CallLeg")
                ._base_manager.filter(account=self, external_id=call_sid)
                .select_related("call")
                .first()
            )
            if leg is None or leg.call_id is None:
                return
            call = leg.call
            call.voicemail_url = url
            call.voicemail_duration = int(duration) if duration not in (None, "") else 0
            call.save(update_fields=["voicemail_url", "voicemail_duration", "updated_at"])

    # ------------------------------------------------------------------
    # Click-to-call.
    # ------------------------------------------------------------------

    def originate(
        self,
        voice_user: models.Model,
        number: str,
        *,
        partner: models.Model | None = None,
        record: bool = False,
        whatsapp: bool = False,
    ) -> models.Model:
        """Dial the agent's own endpoint, then connect it to ``number``.

        The API call rings the agent first (their web client or SIP device);
        the TwiML executed when they answer dials the real destination. The
        pre-created ``outbound_api`` leg carries the facts only this originator
        knows — the medium and the real destination — which the core ledger's
        overwrite guards protect from later status callbacks.
        """

        destination = "".join(ch for ch in number if ch.isdigit() or ch == "+")
        if not destination:
            raise ValidationError("A destination number is required.")
        agent_target = voice_user.twilio_agent_target(self)
        caller_id = voice_user.twilio_caller_id_value(self)
        with system_context(reason="connect.twilio.originate.render"):
            # Routing renders read the whole plan (extensions, ring users),
            # not the calling agent's REBAC slice of it.
            twiml = self._destination_twiml(voice_user, destination, caller_id, whatsapp=whatsapp)
        status_url = self.backend.webhook_url(reverse("twilio_status", kwargs={"account_sqid": self.sqid}))
        recording_url = self.backend.webhook_url(
            reverse("twilio_recording_status", kwargs={"account_sqid": self.sqid})
        )
        client = self.backend.client()
        try:
            call = client.calls.create(
                twiml=twiml,
                to=agent_target,
                from_=caller_id or destination,
                status_callback=status_url,
                status_callback_event=["initiated", "answered", "completed"],
                record=record,
                recording_channels="dual",
                recording_status_callback=recording_url,
                recording_status_callback_event=["completed"],
            )
        except Exception as error:  # noqa: BLE001 — vendor text (it carries the SID) stays out of band.
            raise IntegrationError("Twilio refused to place the call.") from error
        apps_registry = self._meta.apps
        leg = apps_registry.get_model("connect", "CallLeg").objects.record_event(
            self,
            LegEvent(
                external_id=str(call.sid),
                caller=caller_id,
                called=destination,
                to=agent_target,
                technical_direction="outbound_api",
                status=CallStatus.QUEUED,
                medium=CallMedium.WHATSAPP if whatsapp else CallMedium.PHONE,
                caller_voice_user_id=voice_user.pk,
            ),
        )
        apps_registry.get_model("connect", "Call").objects.record_leg_event(leg)
        if partner is not None and leg.partner_id is None:
            with system_context(reason="connect.twilio.originate.partner"):
                leg.partner = partner
                leg.save(update_fields=["partner", "updated_at"])
        return leg

    def _destination_twiml(
        self,
        voice_user: models.Model,
        destination: str,
        caller_id: str,
        *,
        whatsapp: bool,
    ) -> str:
        """Build the far-end TwiML executed once the agent answers."""

        response = VoiceResponse()
        status_url = self.backend.webhook_url(reverse("twilio_status", kwargs={"account_sqid": self.sqid}))
        if len(destination) <= MAX_EXTENSION_LENGTH:
            extension = (
                self._meta.apps.get_model("twilio", "Extension")
                ._base_manager.filter(account=self, number=destination)
                .first()
            )
            if extension is not None:
                return str(extension.render({}))
            _say(response, "Extension not found. Goodbye!", language=voice_user.language)
            response.hangup()
            return str(response)
        dial = response.dial(caller_id=f"whatsapp:{caller_id}" if whatsapp else (caller_id or None))
        if whatsapp:
            # The WhatsApp identity rides inside the TwiML only: a whatsapp:
            # From on the outer agent leg makes Twilio report From=None and
            # kill the call before this verb ever runs.
            dial.whatsapp(
                f"+{destination.lstrip('+')}",
                status_callback=status_url,
                status_callback_event="ringing answered completed",
            )
        else:
            dial.number(
                f"+{destination.lstrip('+')}",
                status_callback=status_url,
                status_callback_event="initiated answered completed",
            )
        return str(response)


class VoiceUserTwilio(Composable, extends="connect.VoiceUser"):
    """Twilio endpoint facts contributed onto ``connect.VoiceUser``.

    A same-row donor: the core profile stays provider-neutral while this addon
    adds the account link, the web-client/SIP endpoint identity, the ring
    order, and the caller-ID choice. The dial walk renders from these fields
    directly — the step order is (client, sip) by their priorities, voicemail
    last — so no separate step table shadows them.
    """


    twilio_account = models.ForeignKey(
        "twilio.TwilioAccount",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="voice_users",
    )
    """Explicit account for multi-account deployments; empty falls back to the
    sole connected account."""
    twilio_username = models.CharField(max_length=64, blank=True, default="")
    twilio_domain = models.ForeignKey(
        "twilio.SipDomain",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="voice_users",
    )
    twilio_extension_number = models.CharField(max_length=16, blank=True, default="", db_index=True)
    """Denormalized from the owning ``twilio.Extension`` row (its save stamps
    it), so cross-provider extension lookups stay a plain column query."""
    twilio_caller_id = models.ForeignKey(
        "twilio.OutgoingCallerId",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="voice_users",
    )
    twilio_sip_enabled = models.BooleanField(default=False)
    twilio_sip_priority = models.PositiveSmallIntegerField(default=2)
    twilio_sip_ring_timeout = models.PositiveSmallIntegerField(default=30)
    twilio_client_enabled = models.BooleanField(default=False)
    twilio_client_priority = models.PositiveSmallIntegerField(default=1)
    twilio_client_ring_timeout = models.PositiveSmallIntegerField(default=10)

    class Meta:
        """Abstract donor merged into ``connect.VoiceUser``."""

        abstract = True

    def clean(self) -> None:
        """Require an endpoint identity once an endpoint is enabled."""

        super().clean()
        if (self.twilio_sip_enabled or self.twilio_client_enabled) and not self.twilio_username:
            raise ValidationError("A Twilio username is required to enable a phone endpoint.")
        if self.twilio_sip_enabled and not self.twilio_domain_id:
            raise ValidationError("A SIP domain is required to enable the SIP phone.")
        if self.twilio_username and not self.twilio_username.isalnum():
            raise ValidationError("The Twilio username must be alphanumeric.")
        account = self.twilio_account_for_user()
        for related in (self.twilio_domain, self.twilio_caller_id):
            if related is not None and account is not None and related.account_id != account.pk:
                raise ValidationError("The phone endpoint and caller ID must belong to the user's Twilio account.")

    def twilio_account_for_user(self) -> models.Model | None:
        """Return the account handling this user's calls (explicit, else sole)."""

        if self.twilio_account_id is not None:
            return self.twilio_account
        account_model = self._meta.apps.get_model("twilio", "TwilioAccount")
        with system_context(reason="connect.twilio.account_for_user"):
            accounts = list(account_model._base_manager.order_by("pk")[:2])
        return accounts[0] if len(accounts) == 1 else None

    def twilio_client_identity(self) -> str:
        """Return the client identity, retaining domain-qualified existing identities."""

        domain = self.twilio_domain
        if not self.twilio_username:
            return ""
        return f"{self.twilio_username}@{domain.domain_name}" if domain else self.twilio_username

    def twilio_sip_uri(self) -> str:
        """Return the SIP endpoint URI for this user's registered device."""

        if not self.twilio_username or self.twilio_domain is None:
            return ""
        return f"sip:{self.twilio_username}@{self.twilio_domain.domain_name}"

    def twilio_caller_id_value(self, account: models.Model) -> str:
        """Return the caller ID for calls this user places — never empty by accident.

        The fallback chain: own verified caller ID → account default → own
        extension → client identity. An empty caller ID would make
        Twilio substitute an arbitrary number.
        """

        if self.twilio_caller_id_id is not None:
            return str(self.twilio_caller_id.number)
        with system_context(reason="connect.twilio.caller_id"):
            default = (
                self._meta.apps.get_model("twilio", "OutgoingCallerId")
                ._base_manager.filter(account=account, is_default=True)
                .first()
            )
        if default is not None:
            return str(default.number)
        if self.twilio_extension_number:
            return str(self.twilio_extension_number)
        identity = self.twilio_client_identity()
        return f"client:{identity}" if identity else ""

    def twilio_agent_target(self, account: models.Model) -> str:
        """Return the API ``to`` value that rings this agent first."""

        steps = self.twilio_dial_steps()
        if not steps:
            raise ValidationError("Enable the Twilio web phone or SIP phone for this user first.")
        kind = steps[0]
        if kind == "sip":
            return self.twilio_sip_uri()
        query = urlencode({"autoAnswer": "yes"})
        return f"client:{self.twilio_client_identity()}?{query}"

    def twilio_dial_steps(self) -> tuple[str, ...]:
        """Return the ring order (endpoint kinds by priority, voicemail last)."""

        endpoints: list[tuple[int, str]] = []
        if self.twilio_client_enabled:
            endpoints.append((int(self.twilio_client_priority), "client"))
        if self.twilio_sip_enabled:
            endpoints.append((int(self.twilio_sip_priority), "sip"))
        steps = [kind for _priority, kind in sorted(endpoints)]
        if self.voicemail_enabled:
            steps.append("voicemail")
        return tuple(steps)

    def twilio_render_dial(self, account: models.Model, step: int, params: Any) -> str:
        """Render one ring-order step; the walk position rides the action URL."""

        steps = self.twilio_dial_steps()
        response = VoiceResponse()
        if step >= len(steps):
            response.hangup()
            return str(response)
        if step == 0 and self.greeting_message:
            _say(response, self.greeting_message, language=self.language, voice=self.voice)
        kind = steps[step]
        if kind == "voicemail":
            return self._twilio_render_voicemail(account, response)
        action = account.backend.webhook_url(
            reverse(
                "twilio_dial_action",
                kwargs={"account_sqid": account.sqid, "voice_user_sqid": self.sqid},
            )
            + f"?step={step}"
        )
        caller_id = self._twilio_incoming_caller_id(account, params)
        status_url = account.backend.webhook_url(reverse("twilio_status", kwargs={"account_sqid": account.sqid}))
        record = "record-from-answer-dual" if self.record_calls else None
        recording_url = account.backend.webhook_url(
            reverse("twilio_recording_status", kwargs={"account_sqid": account.sqid})
        )
        if kind == "sip":
            dial = response.dial(
                timeout=int(self.twilio_sip_ring_timeout),
                caller_id=caller_id or None,
                action=action,
                record=record,
                recording_status_callback=recording_url if record else None,
            )
            dial.sip(self.twilio_sip_uri(), status_callback=status_url)
        else:
            dial = response.dial(
                timeout=int(self.twilio_client_ring_timeout),
                caller_id=caller_id or None,
                action=action,
                record=record,
                recording_status_callback=recording_url if record else None,
            )
            client = dial.client(status_callback=status_url)
            client.identity(self.twilio_client_identity())
        return str(response)

    def twilio_dial_action(self, account: models.Model, step: int, params: Any) -> str:
        """Advance or end the walk from a ``<Dial action>`` callback."""

        parent_status = str(params.get("CallStatus", "") or "")
        dial_status = str(params.get("DialCallStatus", "") or "")
        response = VoiceResponse()
        if parent_status in ("completed", "canceled", "busy", "failed", "no-answer"):
            response.hangup()
            return str(response)
        if dial_status and dial_status not in _ADVANCE_DIAL_STATUSES:
            # The leg was answered (and later ended): the call is over.
            response.hangup()
            return str(response)
        return self.twilio_render_dial(account, step + 1, params)

    def _twilio_render_voicemail(self, account: models.Model, response: VoiceResponse) -> str:
        """Record a voicemail after speaking the user's prompt."""

        prompt = self.voicemail_prompt or "Please leave a message after the beep."
        _say(response, prompt, language=self.language, voice=self.voice)
        response.record(
            max_length=120,
            finish_on_key="#",
            play_beep=True,
            recording_status_callback=account.backend.webhook_url(
                reverse("twilio_vm_status", kwargs={"account_sqid": account.sqid})
            ),
        )
        response.hangup()
        return str(response)

    def _twilio_incoming_caller_id(self, account: models.Model, params: Any) -> str:
        """Return the caller ID presented to this agent for an inbound leg.

        A real external number passes through; a transport URI caller (an
        internal call from another agent's endpoint) is replaced by that
        agent's own caller-ID chain.
        """

        raw = str(params.get("Caller", params.get("From", "")) or "")
        leg_model = self._meta.apps.get_model("connect", "CallLeg")
        if not leg_model.is_endpoint_uri(raw):
            return raw
        calling_user = self._meta.apps.get_model("connect", "VoiceUser").objects.get_by_uri(raw)
        if calling_user is not None:
            return calling_user.twilio_caller_id_value(account)
        return ""


class NumberQuerySet(AngeeQuerySet[Any]):
    """REBAC-scoped Twilio number queryset."""


class NumberManager(AngeeManager.from_queryset(NumberQuerySet)):  # type: ignore[misc]
    """Owns the number sync against the Twilio API."""

    def sync_from_twilio(self, account: models.Model, client: Any) -> int:
        """Reconcile local DIDs with the account's incoming phone numbers.

        Twilio owns number provisioning (numbers are bought and released in
        the vendor console); local rows mirror them and carry the routing
        destination. Rows whose SID vanished from Twilio are removed; webhook
        URLs are pushed for every kept row.
        """

        remote = {str(row.sid): row for row in client.incoming_phone_numbers.list()}
        landed = 0
        kept: list[models.Model] = []
        with system_context(reason="connect.twilio.sync_numbers"):
            local = {str(row.external_id): row for row in self.filter(account=account)}
            for sid, row in remote.items():
                number = local.get(sid)
                if number is None:
                    number = self.model(
                        account=account,
                        external_id=sid,
                        phone_number=str(row.phone_number or ""),
                        friendly_name=str(row.friendly_name or ""),
                    )
                    number.save()
                    landed += 1
                elif number.friendly_name != str(row.friendly_name or ""):
                    number.friendly_name = str(row.friendly_name or "")
                    number.save(update_fields=["friendly_name", "updated_at"])
                kept.append(number)
            for sid, number in local.items():
                if sid not in remote:
                    number.delete()
        for number in kept:
            if not number.is_ignored:
                number.push_to_twilio(client)
        return landed


class Number(SqidMixin, AuditMixin, AngeeModel, concrete=True):
    """One inbound DID and its routing destination."""

    sqid_prefix = "twn_"

    class NumberDestination(models.TextChoices):
        """What answers a call to this number."""

        NONE = "none", "Not Configured"
        USER = "user", "User"
        CALLFLOW = "callflow", "Call Flow"

    account = models.ForeignKey("twilio.TwilioAccount", on_delete=models.CASCADE, related_name="numbers")
    phone_number = models.CharField(max_length=32, db_index=True)
    friendly_name = models.CharField(max_length=255, blank=True, default="")
    external_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    destination = StateField(choices_enum=NumberDestination, default=NumberDestination.NONE)
    voice_user = models.ForeignKey(
        "connect.VoiceUser",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="twilio_numbers",
    )
    callflow = models.ForeignKey(
        "twilio.Callflow",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="numbers",
    )
    is_ignored = models.BooleanField(default=False)
    """Excluded from Connect routing and webhook management."""

    objects = NumberManager()

    class Meta:
        """Django model options for the Twilio number."""

        abstract = True
        ordering = ("phone_number", "sqid")
        rebac_resource_type = "twilio/number"
        constraints = (
            models.UniqueConstraint(fields=("account", "phone_number"), name="%(app_label)s_%(class)s_uniq_number"),
        )

    def __str__(self) -> str:
        """Return the DID for Django displays."""

        return self.phone_number

    def clean(self) -> None:
        """Require the destination row matching the selected kind."""

        super().clean()
        if self.destination == self.NumberDestination.USER and self.voice_user_id is None:
            raise ValidationError({"voice_user": "Select the user this number rings."})
        if self.destination == self.NumberDestination.CALLFLOW and self.callflow_id is None:
            raise ValidationError({"callflow": "Select the call flow this number runs."})

    def push_to_twilio(self, client: Any | None = None) -> None:
        """Point the vendor-side number at this addon's webhooks."""

        backend = self.account.backend
        if not backend.config().auto_sync or not self.external_id:
            return
        client = client or backend.client()
        client.incoming_phone_numbers(self.external_id).update(
            voice_url=backend.webhook_url(reverse("twilio_voice", kwargs={"account_sqid": self.account.sqid})),
            status_callback=backend.webhook_url(reverse("twilio_status", kwargs={"account_sqid": self.account.sqid})),
            sms_url=backend.webhook_url(reverse("twilio_sms", kwargs={"account_sqid": self.account.sqid})),
        )

    def route_call(self, params: Any) -> str:
        """Render the TwiML answering an inbound call to this number."""

        if self.destination == self.NumberDestination.USER and self.voice_user is not None:
            return self.voice_user.twilio_render_dial(self.account, 0, params)
        if self.destination == self.NumberDestination.CALLFLOW and self.callflow is not None:
            return self.callflow.render(params)
        response = VoiceResponse()
        _say(response, "Number not configured. Goodbye!")
        response.hangup()
        return str(response)


class ExtensionQuerySet(AngeeQuerySet[Any]):
    """REBAC-scoped Twilio extension queryset."""


class ExtensionManager(AngeeManager.from_queryset(ExtensionQuerySet)):  # type: ignore[misc]
    """Extension plan lookups."""


class Extension(SqidMixin, AuditMixin, AngeeModel, concrete=True):
    """One internal extension mapped to a user or a call flow."""

    sqid_prefix = "twe_"

    class ExtensionDestination(models.TextChoices):
        """What an extension dials."""

        USER = "user", "User"
        CALLFLOW = "callflow", "Call Flow"

    account = models.ForeignKey("twilio.TwilioAccount", on_delete=models.CASCADE, related_name="extensions")
    number = models.CharField(max_length=16, db_index=True)
    destination = StateField(choices_enum=ExtensionDestination, default=ExtensionDestination.USER)
    voice_user = models.ForeignKey(
        "connect.VoiceUser",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="twilio_extensions",
    )
    callflow = models.ForeignKey(
        "twilio.Callflow",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="extensions",
    )

    objects = ExtensionManager()

    class Meta:
        """Django model options for the Twilio extension."""

        abstract = True
        ordering = ("number", "sqid")
        rebac_resource_type = "twilio/extension"
        constraints = (
            models.UniqueConstraint(fields=("account", "number"), name="%(app_label)s_%(class)s_uniq_exten"),
        )

    def __str__(self) -> str:
        """Return the extension number for Django displays."""

        return self.number

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Persist the extension, maintaining the owner's denormalized number.

        The stamp must clear as well as set: a reassigned or re-pointed
        extension otherwise leaves two users answering to one number and
        ``get_by_extension`` resolving an arbitrary one. Cascade deletes run
        through the ``post_delete`` receiver (``connect.twilio.signals``), not
        this override.
        """

        prior_owner_id = None
        if self.pk is not None:
            prior = type(self)._base_manager.filter(pk=self.pk).first()
            if prior is not None:
                prior_owner_id = prior.voice_user_id
        super().save(*args, **kwargs)
        current_owner_id = (
            self.voice_user_id if self.destination == self.ExtensionDestination.USER else None
        )
        voice_user_model = self._meta.apps.get_model("connect", "VoiceUser")
        if prior_owner_id is not None and prior_owner_id != current_owner_id:
            voice_user_model._base_manager.filter(
                pk=prior_owner_id, twilio_extension_number=self.number
            ).update(twilio_extension_number="")
        if current_owner_id is not None:
            user = self.voice_user
            if user.twilio_extension_number != self.number:
                user.twilio_extension_number = self.number
                user.save(update_fields=["twilio_extension_number", "updated_at"])

    def render(self, params: Any) -> str:
        """Render the TwiML dialing this extension's destination."""

        if self.destination == self.ExtensionDestination.USER and self.voice_user is not None:
            return self.voice_user.twilio_render_dial(self.account, 0, params)
        if self.destination == self.ExtensionDestination.CALLFLOW and self.callflow is not None:
            return self.callflow.render(params)
        response = VoiceResponse()
        _say(response, "Extension not configured!")
        response.hangup()
        return str(response)


class CallflowQuerySet(AngeeQuerySet[Any]):
    """REBAC-scoped call-flow queryset."""


class CallflowManager(AngeeManager.from_queryset(CallflowQuerySet)):  # type: ignore[misc]
    """Call-flow verbs."""


class Callflow(SqidMixin, AuditMixin, AngeeModel, concrete=True):
    """An IVR node: speak a prompt, gather a choice, ring users, or take voicemail."""

    sqid_prefix = "twf_"

    class CallflowGatherInput(models.TextChoices):
        """What the gather listens for."""

        DTMF = "dtmf", "Keypad"
        SPEECH = "speech", "Speech"
        BOTH = "dtmf speech", "Keypad and Speech"

    account = models.ForeignKey("twilio.TwilioAccount", on_delete=models.CASCADE, related_name="callflows")
    name = models.CharField(max_length=255)
    language = models.CharField(max_length=16, blank=True, default="en-US")
    voice = models.CharField(max_length=64, blank=True, default="")
    prompt_message = models.TextField(blank=True, default="")
    gather_enabled = models.BooleanField(default=False)
    gather_input = StateField(choices_enum=CallflowGatherInput, default=CallflowGatherInput.DTMF)
    gather_timeout = models.PositiveSmallIntegerField(default=5)
    gather_digits = models.PositiveSmallIntegerField(default=1)
    gather_hints = models.CharField(max_length=512, blank=True, default="")
    invalid_input_message = models.CharField(max_length=255, blank=True, default="")
    ring_users = models.ManyToManyField("connect.VoiceUser", blank=True, related_name="twilio_callflows")
    record_calls = models.BooleanField(default=False)
    voicemail_enabled = models.BooleanField(default=False)
    voicemail_prompt = models.TextField(blank=True, default="")

    objects = CallflowManager()

    class Meta:
        """Django model options for the Twilio call flow."""

        abstract = True
        ordering = ("name", "sqid")
        rebac_resource_type = "twilio/callflow"

    def __str__(self) -> str:
        """Return the flow name for Django displays."""

        return self.name

    def render(self, params: Any, *, invalid_input: bool = False) -> str:
        """Render this node: prompt (in or out of a gather), then ring or voicemail.

        The prompt speaks inside ``<Gather>`` when input is enabled and as a
        standalone ``<Say>`` otherwise, so a pure announcement node needs no
        gather. With ring users the node emits one ``<Dial>`` carrying every
        user's endpoints; without any it falls to voicemail or an explicit
        dead-end message.
        """

        response = VoiceResponse()
        if invalid_input and self.invalid_input_message:
            _say(response, self.invalid_input_message, language=self.language, voice=self.voice)
        if self.gather_enabled:
            gather = response.gather(
                action=self.account.backend.webhook_url(reverse("twilio_gather", kwargs={"callflow_sqid": self.sqid})),
                method="POST",
                timeout=int(self.gather_timeout),
                num_digits=int(self.gather_digits),
                input=str(self.gather_input),
                language=self.language or "en-US",
                hints=self.gather_hints or None,
            )
            if self.prompt_message:
                gather.say(self.prompt_message, language=self.language or "en-US", voice=self.voice or "Woman")
        elif self.prompt_message:
            _say(response, self.prompt_message, language=self.language, voice=self.voice)
        # twilio_domain feeds every rendered endpoint URI; join it up front.
        users = list(self.ring_users.filter(active=True).select_related("twilio_domain")) if self.pk else []
        if users:
            self._render_ring(response, users, params)
        elif not self.gather_enabled:
            if self.voicemail_enabled:
                self._render_voicemail(response)
            else:
                _say(response, "This call flow has no actions!", language=self.language, voice=self.voice)
                response.hangup()
        return str(response)

    def _render_ring(self, response: VoiceResponse, users: list[models.Model], params: Any) -> None:
        """Dial every ring user's enabled endpoints in one ``<Dial>``."""

        caller = str(params.get("Caller", params.get("From", "")) or "")
        leg_model = self._meta.apps.get_model("connect", "CallLeg")
        caller_id = caller if not leg_model.is_endpoint_uri(caller) else None
        record = "record-from-answer-dual" if self.record_calls else None
        dial = response.dial(
            caller_id=caller_id,
            record=record,
            recording_status_callback=(
                self.account.backend.webhook_url(
                    reverse("twilio_recording_status", kwargs={"account_sqid": self.account.sqid})
                )
                if record
                else None
            ),
        )
        status_url = self.account.backend.webhook_url(
            reverse("twilio_status", kwargs={"account_sqid": self.account.sqid})
        )
        for user in users:
            for kind in user.twilio_dial_steps():
                if kind == "sip":
                    dial.sip(user.twilio_sip_uri(), status_callback=status_url)
                elif kind == "client":
                    client = dial.client(status_callback=status_url)
                    client.identity(user.twilio_client_identity())

    def _render_voicemail(self, response: VoiceResponse) -> None:
        """Record a voicemail after the flow's own prompt."""

        prompt = self.voicemail_prompt or "Please leave a message after the beep."
        _say(response, prompt, language=self.language, voice=self.voice)
        response.record(
            max_length=120,
            finish_on_key="#",
            play_beep=True,
            recording_status_callback=self.account.backend.webhook_url(
                reverse("twilio_vm_status", kwargs={"account_sqid": self.account.sqid})
            ),
        )
        response.hangup()

    def gather_action(self, params: Any) -> str:
        """Route a gather result to the matching choice's extension."""

        digits = str(params.get("Digits", "") or "")
        speech = str(params.get("SpeechResult", "") or "").strip().lower()
        with system_context(reason="connect.twilio.gather"):
            # One bracket for the whole verb — the invalid-input re-render
            # reads the ring users too, so it must stay self-contained.
            for choice in self.choices.select_related("extension").all():
                if digits and choice.digits == digits:
                    return choice.extension.render(params)
                if speech and choice.speech and choice.speech.strip().lower() in speech:
                    return choice.extension.render(params)
            return self.render(params, invalid_input=True)


class CallflowChoice(SqidMixin, AngeeModel, concrete=True):
    """One gather choice: digits or a spoken phrase routed to an extension."""

    sqid_prefix = "twc_"

    callflow = models.ForeignKey("twilio.Callflow", on_delete=models.CASCADE, related_name="choices")
    digits = models.CharField(max_length=8)
    speech = models.CharField(max_length=64, blank=True, default="")
    extension = models.ForeignKey("twilio.Extension", on_delete=models.PROTECT, related_name="callflow_choices")

    class Meta:
        """Django model options for the call-flow choice."""

        abstract = True
        ordering = ("digits", "sqid")
        rebac_resource_type = "twilio/callflowchoice"

    def __str__(self) -> str:
        """Return the choice digits for Django displays."""

        return self.digits


class OutgoingCallerIdQuerySet(AngeeQuerySet[Any]):
    """REBAC-scoped caller-ID queryset."""


class OutgoingCallerIdManager(AngeeManager.from_queryset(OutgoingCallerIdQuerySet)):  # type: ignore[misc]
    """Owns caller-ID sync and the validation flow."""

    def sync_from_twilio(self, account: models.Model, client: Any) -> int:
        """Reconcile both vendor lists: verified caller IDs and owned numbers."""

        landed = 0
        with system_context(reason="connect.twilio.sync_callerids"):
            landed += self._sync_batch(
                account,
                self.model.CallerIdKind.VERIFIED,
                {
                    str(row.sid): (str(row.phone_number or ""), str(row.friendly_name or ""))
                    for row in client.outgoing_caller_ids.list()
                },
            )
            landed += self._sync_batch(
                account,
                self.model.CallerIdKind.OWNED_NUMBER,
                {
                    str(row.sid): (str(row.phone_number or ""), str(row.friendly_name or ""))
                    for row in client.incoming_phone_numbers.list()
                },
            )
            if not self.filter(account=account, is_default=True).exists():
                first = self.filter(account=account).order_by("pk").first()
                if first is not None:
                    first.is_default = True
                    first.save(update_fields=["is_default", "updated_at"])
        return landed

    def _sync_batch(self, account: models.Model, kind: str, remote: dict[str, tuple[str, str]]) -> int:
        """Upsert one ``kind`` batch and drop local rows gone from Twilio."""

        landed = 0
        local = {str(row.external_id): row for row in self.filter(account=account, kind=kind)}
        for sid, (number, friendly_name) in remote.items():
            row = local.get(sid)
            if row is None:
                self.model(
                    account=account,
                    kind=kind,
                    external_id=sid,
                    number=number,
                    friendly_name=friendly_name or number,
                    status=self.model.CallerIdValidationStatus.VALIDATED,
                ).save()
                landed += 1
            elif row.friendly_name != (friendly_name or number):
                row.friendly_name = friendly_name or number
                row.save(update_fields=["friendly_name", "updated_at"])
        for sid, row in local.items():
            if sid not in remote:
                row.delete()
        return landed


class OutgoingCallerId(SqidMixin, AuditMixin, AngeeModel, concrete=True):
    """One outbound caller ID: a verified external number or an owned DID."""

    sqid_prefix = "twi_"

    class CallerIdKind(models.TextChoices):
        """Where the caller ID comes from."""

        VERIFIED = "verified", "Verified Caller ID"
        OWNED_NUMBER = "owned_number", "Owned Number"

    class CallerIdValidationStatus(models.TextChoices):
        """Verification state of an external caller ID."""

        NOT_VALIDATED = "not_validated", "Not Validated"
        VALIDATED = "validated", "Validated"
        VALIDATION_FAILED = "validation_failed", "Validation Failed"

    account = models.ForeignKey("twilio.TwilioAccount", on_delete=models.CASCADE, related_name="caller_ids")
    friendly_name = models.CharField(max_length=255)
    number = models.CharField(max_length=32, db_index=True)
    kind = StateField(choices_enum=CallerIdKind, default=CallerIdKind.VERIFIED)
    status = StateField(choices_enum=CallerIdValidationStatus, default=CallerIdValidationStatus.NOT_VALIDATED)
    is_default = models.BooleanField(default=False)
    external_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    validation_code = models.CharField(max_length=16, blank=True, default="")

    objects = OutgoingCallerIdManager()

    class Meta:
        """Django model options for the outgoing caller ID."""

        abstract = True
        ordering = ("number", "sqid")
        rebac_resource_type = "twilio/outgoingcallerid"
        constraints = (
            models.UniqueConstraint(fields=("account", "number"), name="%(app_label)s_%(class)s_uniq_callerid"),
            # The database is the authority on "one default per account"; the
            # save() demotion is the convenience, this is the guard.
            models.UniqueConstraint(
                fields=("account",),
                condition=models.Q(is_default=True),
                name="%(app_label)s_%(class)s_uniq_default",
            ),
        )

    def __str__(self) -> str:
        """Return the caller ID for Django displays."""

        return f"{self.friendly_name} <{self.number}>"

    def clean(self) -> None:
        """Enforce E.164 shape and the validated-default rule."""

        super().clean()
        if not self.number.startswith("+") or not self.number[1:].isdigit():
            raise ValidationError({"number": "Caller IDs must be E.164 (+ followed by digits)."})
        validated = self.status == self.CallerIdValidationStatus.VALIDATED
        if self.is_default and self.kind == self.CallerIdKind.VERIFIED and not validated:
            raise ValidationError({"is_default": "Only a validated caller ID can be the default."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Persist the row, keeping at most one default per account.

        Demotion runs first, in the same transaction, so the partial unique
        default constraint never trips while moving the default between rows.
        """

        with transaction.atomic():
            if self.is_default:
                type(self)._base_manager.filter(account=self.account, is_default=True).exclude(
                    pk=self.pk
                ).update(is_default=False)
            super().save(*args, **kwargs)

    def start_validation(self) -> str:
        """Ask Twilio to verify this external number; return the code to enter.

        Twilio supports outgoing-caller-ID verification in the US1 region only;
        the status callback lands on the caller-ID webhook.
        """

        backend = self.account.backend
        if backend.config().region != "us1":
            raise ValidationError("Twilio validates outgoing caller IDs in the US1 region only.")
        callback = backend.webhook_url(
            reverse("twilio_callerid_status", kwargs={"account_sqid": self.account.sqid})
        )
        try:
            result = backend.client().validation_requests.create(
                phone_number=self.number,
                friendly_name=self.friendly_name,
                status_callback=callback,
            )
        except Exception as error:  # noqa: BLE001 — vendor text (it carries the SID) stays out of band.
            raise IntegrationError("Twilio refused the caller ID validation request.") from error
        with system_context(reason="connect.twilio.callerid_validate"):
            self.validation_code = str(getattr(result, "validation_code", "") or "")
            self.save(update_fields=["validation_code", "updated_at"])
        return self.validation_code

    @classmethod
    def record_validation_status(cls, account: models.Model, params: Any) -> None:
        """Apply a verification status callback to the matching caller ID."""

        number = str(params.get("Called", params.get("To", "")) or "") or str(params.get("PhoneNumber", "") or "")
        verified = str(params.get("VerificationStatus", "") or "") == "success"
        with system_context(reason="connect.twilio.callerid_status"):
            row = cls._base_manager.filter(account=account, number=number, kind=cls.CallerIdKind.VERIFIED).first()
            if row is None:
                return
            row.status = (
                cls.CallerIdValidationStatus.VALIDATED if verified else cls.CallerIdValidationStatus.VALIDATION_FAILED
            )
            if verified:
                row.external_id = str(params.get("OutgoingCallerIdSid", "") or row.external_id)
            row.save(update_fields=["status", "external_id", "updated_at"])


class SipDomainQuerySet(AngeeQuerySet[Any]):
    """REBAC-scoped SIP domain queryset."""


class SipDomainManager(AngeeManager.from_queryset(SipDomainQuerySet)):  # type: ignore[misc]
    """Owns the SIP domain import against the Twilio API."""

    def sync_from_twilio(self, account: models.Model, client: Any) -> int:
        """Import the account's existing SIP domains.

        Domain and credential provisioning stays in the Twilio console for
        now (a staged follow-up); the import makes registered SIP endpoints
        routable and the client identity domain resolvable.
        """

        landed = 0
        with system_context(reason="connect.twilio.sync_domains"):
            local = {str(row.external_id): row for row in self.filter(account=account)}
            for row in client.sip.domains.list():
                sid = str(row.sid)
                subdomain = str(row.domain_name or "").split(".", 1)[0]
                domain = local.get(sid)
                if domain is None:
                    self.model(
                        account=account,
                        external_id=sid,
                        subdomain=subdomain,
                        friendly_name=str(row.friendly_name or ""),
                    ).save()
                    landed += 1
        return landed


class SipDomain(SqidMixin, AuditMixin, AngeeModel, concrete=True):
    """One Twilio SIP domain carrying registered devices and client identities."""

    sqid_prefix = "twd_"

    account = models.ForeignKey("twilio.TwilioAccount", on_delete=models.CASCADE, related_name="sip_domains")
    subdomain = models.CharField(max_length=64, db_index=True)
    friendly_name = models.CharField(max_length=255, blank=True, default="")
    external_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    sip_registration = models.BooleanField(default=True)

    objects = SipDomainManager()

    class Meta:
        """Django model options for the SIP domain."""

        abstract = True
        ordering = ("subdomain", "sqid")
        rebac_resource_type = "twilio/sipdomain"
        constraints = (
            models.UniqueConstraint(fields=("account", "subdomain"), name="%(app_label)s_%(class)s_uniq_subdomain"),
        )

    def __str__(self) -> str:
        """Return the full domain name for Django displays."""

        return self.domain_name

    @property
    def domain_name(self) -> str:
        """Return the full vendor domain (``<subdomain>.sip.twilio.com``)."""

        return f"{self.subdomain}.sip.twilio.com"

    def route_call(self, params: Any) -> str:
        """Route an outbound call a registered SIP endpoint placed.

        Strips the SIP envelope off the dialed value, then delegates to the
        account's shared dialed-value routing (extension, external number, or
        a spoken error — never a loop back inbound).
        """

        dialed = str(params.get("To", params.get("Called", "")) or "")
        if dialed.startswith("sip:"):
            dialed = dialed[4:].partition("@")[0]
        return self.account.route_dialed(dialed, params)

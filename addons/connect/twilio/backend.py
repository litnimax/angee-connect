"""Twilio implementations of the Connect and messaging provider seams.

Three impls, one vendor:

- :class:`TwilioAccountBackend` (``BridgeImpl``) — bound to the
  ``twilio.TwilioAccount`` bridge row; owns the REST client, webhook signature
  validation, media-proxy credentials, and the sync drive.
- :class:`TwilioTelephonyBackend` (``connect.base`` seam) — per-voice-user
  click-to-call and endpoint URI resolution.
- :class:`TwilioMessagingBackend` (``angee.messaging`` seam) — SMS/WhatsApp
  outbound delivery for a per-number messaging channel; inbound rides the
  webhook views into ``Message.objects.ingest``.

Vendor SDK quirks stay here and in the models' render verbs; the ledger and
messaging only ever see neutral events (`docs/backend/guidelines.md`, "Vendor
SDK clients are details").
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import urljoin, urlparse

from angee.integrate.errors import IntegrationError
from angee.integrate.impl import BridgeImpl
from angee.messaging.backends import ChannelBackend, DeliveryOutcome, ParsedMessage
from connect.base.backends import TelephonyBackend
from django.apps import apps
from django.core.exceptions import ValidationError
from pydantic import BaseModel, Field, field_validator
from rebac import system_context

from twilio.request_validator import RequestValidator
from twilio.rest import Client

if TYPE_CHECKING:
    from django.db import models

TWILIO_MEDIA_HOST_SUFFIX = ".twilio.com"
"""Only ``*.twilio.com`` media URLs ever receive the account credentials — an
External-Storage bucket URL must not see the auth token."""


class TwilioAccountConfig(BaseModel):
    """Operator-tunable account settings validated into ``Bridge.config``."""

    region: str = Field(default="us1", description="Twilio home region (us1, ie1, au1).")
    edge: str = Field(default="", description="Twilio edge location; empty keeps the default.")
    webhook_base_url: str = Field(
        default="",
        description="Public base URL Twilio calls back on (https://host).",
    )
    verify_requests: bool = Field(default=True, description="Validate X-Twilio-Signature on webhooks.")
    auto_sync: bool = Field(default=True, description="Push local configuration changes to Twilio.")

    @field_validator("webhook_base_url")
    @classmethod
    def validate_webhook_base_url(cls, value: str) -> str:
        """Only publish callbacks to a public HTTPS origin."""

        value = value.strip().rstrip("/")
        if value:
            parsed = urlparse(value)
            if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                    or parsed.password or parsed.query or parsed.fragment or parsed.path):
                raise ValueError("The webhook base URL must be an HTTPS origin (https://host).")
        return value


class TwilioAccountBackend(BridgeImpl):
    """The one implementation behind a ``twilio.TwilioAccount`` bridge row."""

    key = "twilio"
    registry_setting = "CONNECT_TWILIO_BACKEND_CLASSES"
    label = "Twilio"
    icon = "phone"
    category = "telephony"
    defaults: ClassVar[dict[str, Any]] = {"vendor": "twilio"}
    config_model = TwilioAccountConfig

    client_class: ClassVar[type[Client]] = Client
    """Test seam: suites substitute a stub client class."""

    def client(self) -> Client:
        """Return an authenticated REST client for the bound account."""

        material = self.bridge.credential_material()
        client = self.client_class(material["username"], material["password"])
        config = self.config()
        if config.region and config.region != "us1":
            client.region = config.region
        if config.edge:
            client.edge = config.edge
        return client

    def config(self) -> TwilioAccountConfig:
        """Return the validated account configuration."""

        return TwilioAccountConfig.model_validate(self.bridge.config or {})

    def test_connection(self) -> str:
        """Prove the credentials by fetching the account itself.

        The account fetch is the one probe every account answers; the Balance
        endpoint is absent on some (trial) accounts, so it only decorates the
        message when available.
        """

        material = self.bridge.credential_material()
        client = self.client()
        try:
            account = client.api.accounts(material["username"]).fetch()
        except Exception as error:  # noqa: BLE001 — vendor text must not reach the operator.
            raise IntegrationError("Twilio rejected the account credentials.") from error
        message = f"Connected. Account: {account.friendly_name} ({account.status})."
        try:
            balance = client.balance.fetch()
        except Exception:  # noqa: BLE001 — no Balance API on this account; the probe already passed.
            return message
        return f"{message} Balance: {balance.balance} {balance.currency}"

    def verify_webhook(self, request: Any) -> bool:
        """Validate one inbound webhook's ``X-Twilio-Signature``.

        Twilio signs the public HTTPS URL (query string included) plus the POST
        form parameters — only the form body, never route/query values merged
        in by the framework. The public URL is rebuilt from the configured
        ``webhook_base_url`` because the request may arrive behind a proxy.
        """

        config = self.config()
        if not config.verify_requests:
            return True
        signature = request.headers.get("X-Twilio-Signature", "")
        if not signature:
            return False
        base = config.webhook_base_url or request.build_absolute_uri("/")
        url = urljoin(base, request.get_full_path()).replace("http://", "https://", 1)
        validator = RequestValidator(self.bridge.credential_material()["password"])
        return bool(validator.validate(url, request.POST.dict(), signature))

    def webhook_url(self, path: str) -> str:
        """Return the public callback URL Twilio should call for ``path``.

        ``path`` is a root-relative URL from ``reverse()`` — the URLconf owns
        the route layout; this method owns only the public base.
        """

        config = self.config()
        if not config.webhook_base_url:
            raise ValidationError(
                "Set webhook_base_url on the Twilio account before publishing webhook URLs."
            )
        return config.webhook_base_url.rstrip("/") + "/" + path.lstrip("/")

    def media_auth(self, media_url: str) -> tuple[str, str] | None:
        """Return HTTP Basic credentials for the account's own media host only."""

        host = urlparse(media_url).hostname or ""
        if not host.endswith(TWILIO_MEDIA_HOST_SUFFIX):
            return None
        material = self.bridge.credential_material()
        return material["username"], material["password"]


class TwilioTelephonyBackend(TelephonyBackend):
    """Click-to-call and endpoint resolution through the user's Twilio account."""

    key = "twilio"
    label = "Twilio"
    extension_number_field = "twilio_extension_number"

    def originate(
        self,
        number: str,
        *,
        partner: models.Model | None = None,
        record: bool | None = None,
        whatsapp: bool = False,
    ) -> models.Model:
        """Place a click-to-call: dial the agent's endpoint, then the destination.

        Delegated to the account row, which owns the API call, the TwiML for
        the far end, and the pre-created ledger leg carrying the facts only the
        originator knows (medium, the real destination).
        """

        voice_user = self.voice_user
        account = voice_user.twilio_account_for_user()
        if account is None:
            raise ValidationError("No connected Twilio account handles this user's calls.")
        should_record = voice_user.record_calls if record is None else record
        return account.originate(
            voice_user,
            number,
            partner=partner,
            record=should_record,
            whatsapp=whatsapp,
        )

    @classmethod
    def media_auth(cls, media_url: str, *, account: models.Model | None = None) -> tuple[str, str] | None:
        """Answer for Twilio-hosted media through the owning account.

        ``account`` is the recording's own provider account (the ledger row
        knows it); without one — an account-less recording — the sole
        connected account answers, and several accounts answer nothing rather
        than guess. Host scoping stays with the account backend.
        """

        account_model = apps.get_model("twilio", "TwilioAccount")
        with system_context(reason="connect.twilio.media_auth"):
            if account is not None:
                twilio_account = account_model._base_manager.filter(pk=account.pk).first()
            else:
                accounts = list(account_model._base_manager.order_by("pk")[:2])
                twilio_account = accounts[0] if len(accounts) == 1 else None
            if twilio_account is None:
                return None
            return twilio_account.backend.media_auth(media_url)

    @classmethod
    def user_for_uri(cls, uri: str) -> models.Model | None:
        """Resolve an unambiguous active endpoint, scoped to its declared domain."""

        value = (uri or "").strip()
        for scheme in ("sip:", "client:"):
            if value.startswith(scheme):
                value = value[len(scheme) :]
                break
        userinfo, _, host = value.partition("@")
        if not userinfo:
            return None
        voice_user_model = apps.get_model("connect", "VoiceUser")
        with system_context(reason="connect.twilio.user_for_uri"):
            candidates = voice_user_model._base_manager.filter(twilio_username=userinfo, active=True)
            if host:
                suffix = ".sip.twilio.com"
                if not host.endswith(suffix):
                    return None
                candidates = candidates.filter(twilio_domain__subdomain=host[:-len(suffix)])
            else:
                candidates = candidates.filter(twilio_domain__isnull=True)
            matches = list(candidates[:2])
            return matches[0] if len(matches) == 1 else None


class TwilioMessagingConfig(BaseModel):
    """Per-channel messaging settings validated into ``Bridge.config``."""

    from_number: str = Field(default="", description="E.164 sending number this channel owns.")
    whatsapp: bool = Field(default=False, description="Send and receive as WhatsApp instead of SMS.")


class TwilioMessagingBackend(ChannelBackend):
    """Outbound SMS/WhatsApp delivery for one per-number messaging channel.

    Inbound does not poll: Twilio pushes to the ``twilio/sms`` webhook, which
    maps the form into a :class:`ParsedMessage` and calls the shared ingest
    owner. This backend therefore only implements ``deliver`` and the
    connection probe.
    """

    key = "twilio"
    label = "Twilio SMS/WhatsApp"
    icon = "message-square"
    message_platform = "phone"
    quote_edges = False
    defaults: ClassVar[dict[str, Any]] = {"vendor": "twilio"}
    config_model = TwilioMessagingConfig

    client_class: ClassVar[type[Client]] = Client
    """Test seam: suites substitute a stub client class."""

    def fetch_messages(self) -> list[ParsedMessage]:
        """Return nothing — inbound arrives through the webhook, not a poll."""

        return []

    def deliver(self, message: Any) -> DeliveryOutcome:
        """Send one outbound message through the Twilio Messages API.

        Messaging settles the returned provider identity under its delivery
        claim. The backend performs transport only and never saves the message.
        """

        config = TwilioMessagingConfig.model_validate(self.bridge.config or {})
        if not config.from_number:
            return DeliveryOutcome(accepted=False)
        thread_peer = ""
        if message.thread is not None and isinstance(message.thread.metadata, dict):
            # The adapter stamps the peer number into the thread's creation
            # metadata (identity.py); the map's namespaced thread key is not
            # ours to decode.
            thread_peer = str(message.thread.metadata.get("peer", "") or "")
        recipient = str(message.metadata.get("recipient", "") or "") or thread_peer
        if not recipient:
            return DeliveryOutcome(accepted=False)
        body = self._outbound_text(message)
        prefix = "whatsapp:" if config.whatsapp else ""
        credential = self.bridge.credential
        material = credential.handler.reveal(credential)
        client = self.client_class(material["username"], material["password"])
        result = client.messages.create(
            to=f"{prefix}{recipient}",
            from_=f"{prefix}{config.from_number}",
            body=body,
        )
        if getattr(result, "error_code", None):
            return DeliveryOutcome(accepted=False)
        return DeliveryOutcome(accepted=True, provider_id=str(result.sid))

    @staticmethod
    def _outbound_text(message: Any) -> str:
        """Render the outbound text from the message's canonical body parts.

        ``preview`` is a truncated denormalization; the Part/Fragment tree owns
        the body (the email backend's rendering precedent). Falls back to the
        preview only when the message carries no text parts.
        """

        part_model = message._meta.apps.get_model("messaging", "Part")
        texts = [
            str(part.fragment.text)
            for part in part_model.objects.reading_order_for_message(message)
            if part.role not in (part_model.PartRole.TITLE, part_model.PartRole.HEADER)
            and part.fragment_id is not None
            and part.type.casefold() != "text/html"
        ]
        return "\n\n".join(texts) or str(message.preview or "")

"""GraphQL schema contributions for the Twilio provider addon.

The account connects through an authored mutation (network preflight before
persistence); configuration rows are managed resources gated on the account's
REBAC arms; the vendor verbs (sync, caller-ID validation, messaging-channel
creation) are ``ActionResult`` mutations dispatching to the owning model or
service.
"""

from __future__ import annotations

import logging
from typing import Any, cast

import strawberry
import strawberry_django
from angee.graphql.actions import (
    ActionResult,
    action_guard,
    authorized_action_target,
    session_user,
)
from angee.graphql.data.hasura import hasura_model_resource
from angee.graphql.capabilities import permissions_field
from angee.graphql.node import AngeeNode
from angee.graphql.relations import actor_scoped_to_one
from angee.iam.permissions import ADMIN_PERMISSION_CLASSES
from angee.integrate.errors import IntegrationError
from connect.base.schema import VoiceUserType
from connect.twilio.connect import (
    create_twilio_account,
    create_twilio_messaging_channel,
)
from django.apps import apps
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from strawberry import auto

logger = logging.getLogger(__name__)

TwilioAccount = apps.get_model("twilio", "TwilioAccount")
Number = apps.get_model("twilio", "Number")
Extension = apps.get_model("twilio", "Extension")
Callflow = apps.get_model("twilio", "Callflow")
CallflowChoice = apps.get_model("twilio", "CallflowChoice")
OutgoingCallerId = apps.get_model("twilio", "OutgoingCallerId")
SipDomain = apps.get_model("twilio", "SipDomain")
VoiceUser = apps.get_model("connect", "VoiceUser")


@strawberry_django.type(TwilioAccount)
class TwilioAccountType(AngeeNode):
    """One connected Twilio account."""

    permissions = permissions_field(("write",))

    display_name: auto
    lifecycle: auto
    runtime_status: auto
    config: auto
    last_sync_completed_at: auto
    sync_stage: auto
    created_at: auto
    updated_at: auto


@strawberry_django.type(Number)
class TwilioNumberType(AngeeNode):
    """One inbound DID and its routing destination."""

    phone_number: auto
    friendly_name: auto
    external_id: auto
    destination: auto
    is_ignored: auto
    created_at: auto
    updated_at: auto

    account: TwilioAccountType | None = actor_scoped_to_one("account")
    voice_user: VoiceUserType | None = actor_scoped_to_one("voice_user")
    callflow: "TwilioCallflowType | None" = actor_scoped_to_one("callflow")


@strawberry_django.type(Extension)
class TwilioExtensionType(AngeeNode):
    """One internal extension."""

    number: auto
    destination: auto
    created_at: auto
    updated_at: auto

    account: TwilioAccountType | None = actor_scoped_to_one("account")
    voice_user: VoiceUserType | None = actor_scoped_to_one("voice_user")
    callflow: "TwilioCallflowType | None" = actor_scoped_to_one("callflow")


@strawberry_django.type(Callflow)
class TwilioCallflowType(AngeeNode):
    """One IVR node."""

    name: auto
    language: auto
    voice: auto
    prompt_message: auto
    gather_enabled: auto
    gather_input: auto
    gather_timeout: auto
    gather_digits: auto
    invalid_input_message: auto
    record_calls: auto
    voicemail_enabled: auto
    created_at: auto
    updated_at: auto

    account: TwilioAccountType | None = actor_scoped_to_one("account")


@strawberry_django.type(CallflowChoice)
class TwilioCallflowChoiceType(AngeeNode):
    """One gather choice."""

    digits: auto
    speech: auto

    callflow: TwilioCallflowType | None = actor_scoped_to_one("callflow")
    extension: TwilioExtensionType | None = actor_scoped_to_one("extension")


@strawberry_django.type(OutgoingCallerId)
class TwilioOutgoingCallerIdType(AngeeNode):
    """One outbound caller ID."""

    friendly_name: auto
    number: auto
    kind: auto
    status: auto
    is_default: auto
    validation_code: auto
    created_at: auto
    updated_at: auto

    account: TwilioAccountType | None = actor_scoped_to_one("account")


@strawberry_django.type(SipDomain)
class TwilioSipDomainType(AngeeNode):
    """One imported SIP domain."""

    subdomain: auto
    friendly_name: auto
    sip_registration: auto
    created_at: auto
    updated_at: auto

    account: TwilioAccountType | None = actor_scoped_to_one("account")

    @strawberry_django.field(only=["subdomain"])
    def domain_name(self) -> str:
        """Return the full vendor domain name."""

        return cast(Any, self).domain_name


@strawberry_django.type(VoiceUser, name="VoiceUserType", extend=True)
class TwilioVoiceUserFields:
    """Provider-owned endpoint configuration on the shared voice profile."""

    twilio_username: auto
    twilio_client_enabled: auto
    twilio_client_priority: auto
    twilio_client_ring_timeout: auto
    twilio_sip_enabled: auto
    twilio_sip_priority: auto
    twilio_sip_ring_timeout: auto
    twilio_extension_number: auto
    twilio_account: TwilioAccountType | None = actor_scoped_to_one("twilio_account")
    twilio_domain: TwilioSipDomainType | None = actor_scoped_to_one("twilio_domain")
    twilio_caller_id: TwilioOutgoingCallerIdType | None = actor_scoped_to_one("twilio_caller_id")


_ACCOUNT_RESOURCE = hasura_model_resource(
    TwilioAccountType,
    model=TwilioAccount,
    name="twilio_accounts",
    filterable=["id", "lifecycle"],
    sortable=["created_at"],
    aggregatable=["id"],
    insert=False,
    update=False,
    delete=False,
    id_column="sqid",
)

_NUMBER_RESOURCE = hasura_model_resource(
    TwilioNumberType,
    model=Number,
    name="twilio_numbers",
    filterable=["id", "phone_number", "destination", "is_ignored"],
    sortable=["phone_number", "created_at"],
    aggregatable=["id"],
    insert=False,
    delete=False,
    id_column="sqid",
)

_EXTENSION_RESOURCE = hasura_model_resource(
    TwilioExtensionType,
    model=Extension,
    name="twilio_extensions",
    filterable=["id", "number", "destination"],
    sortable=["number", "created_at"],
    aggregatable=["id"],
    id_column="sqid",
)

_CALLFLOW_RESOURCE = hasura_model_resource(
    TwilioCallflowType,
    model=Callflow,
    name="twilio_callflows",
    filterable=["id", "name"],
    sortable=["name", "created_at"],
    aggregatable=["id"],
    id_column="sqid",
)

_CALLFLOW_CHOICE_RESOURCE = hasura_model_resource(
    TwilioCallflowChoiceType,
    model=CallflowChoice,
    name="twilio_callflow_choices",
    filterable=["id", "digits"],
    sortable=["digits"],
    aggregatable=["id"],
    id_column="sqid",
)

_CALLER_ID_RESOURCE = hasura_model_resource(
    TwilioOutgoingCallerIdType,
    model=OutgoingCallerId,
    name="twilio_caller_ids",
    filterable=["id", "number", "kind", "status", "is_default"],
    sortable=["number", "created_at"],
    aggregatable=["id"],
    id_column="sqid",
)

_SIP_DOMAIN_RESOURCE = hasura_model_resource(
    TwilioSipDomainType,
    model=SipDomain,
    name="twilio_sip_domains",
    filterable=["id", "subdomain"],
    sortable=["subdomain", "created_at"],
    aggregatable=["id"],
    insert=False,
    delete=False,
    id_column="sqid",
)


@strawberry.type
class TwilioClientTokenType:
    """One minted Voice SDK access token for the session user's web phone."""

    token: str
    identity: str
    edge: str
    record_calls: bool


@strawberry.type
class ConnectTwilioMutation:
    """Console verbs for the Twilio provider."""

    @strawberry.mutation
    @sensitive_variables("api_key_secret")
    @action_guard("Could not configure the Twilio account.")
    def configure_twilio_voice(
        self, info: strawberry.Info, id: strawberry.ID, webhook_base_url: str,
        api_key_sid: str = "", api_key_secret: str = "",
    ) -> ActionResult:
        """Configure callbacks and optionally replace the web phone signing key."""

        account = authorized_action_target(info, TwilioAccount, id, "write")
        account.configure_voice(
            webhook_base_url=webhook_base_url, api_key_sid=api_key_sid, api_key_secret=api_key_secret,
        )
        return ActionResult(ok=True, message="Voice settings saved. Provision the voice application and sync the account.")

    @strawberry.mutation(permission_classes=ADMIN_PERMISSION_CLASSES)
    @sensitive_variables("auth_token", "api_key_secret")
    def connect_twilio_account(
        self,
        info: strawberry.Info,
        name: str,
        account_sid: str,
        auth_token: str,
        webhook_base_url: str = "",
        api_key_sid: str = "",
        api_key_secret: str = "",
    ) -> TwilioAccountType:
        """Verify Twilio credentials and create the connected account."""

        return cast(
            TwilioAccountType,
            create_twilio_account(
                session_user(info),
                name=name,
                account_sid=account_sid,
                auth_token=auth_token,
                webhook_base_url=webhook_base_url,
                api_key_sid=api_key_sid,
                api_key_secret=api_key_secret,
            ),
        )

    @strawberry.mutation
    @action_guard("Could not provision the voice application.", errors=(IntegrationError,))
    def provision_twilio_voice_app(self, info: strawberry.Info, id: strawberry.ID) -> ActionResult:
        """Create or re-point the account's Voice SDK application."""

        account = authorized_action_target(info, TwilioAccount, id, "write")
        sid = account.ensure_voice_application()
        return ActionResult(ok=True, message=f"Voice application ready ({sid}).")

    @strawberry.mutation
    def twilio_client_token(self, info: strawberry.Info) -> TwilioClientTokenType:
        """Mint the session user's own Voice SDK token.

        Always the caller's own voice profile — the web phone cannot mint a
        token for someone else's identity. Raises the profile/key validation
        errors in band as GraphQL errors (the softphone shows "no web phone").
        """

        user = session_user(info)
        voice_user = VoiceUser.objects.filter(user=user).select_related("twilio_account").first()
        if voice_user is None:
            raise ValidationError("You have no voice profile.")
        account = voice_user.twilio_account_for_user()
        if account is None:
            raise ValidationError("No connected Twilio account handles this user's calls.")
        payload = account.client_token(voice_user)
        return TwilioClientTokenType(
            token=str(payload["token"]),
            identity=str(payload["identity"]),
            edge=str(payload["edge"]),
            record_calls=bool(payload["record_calls"]),
        )

    @strawberry.mutation
    @action_guard("Could not sync the Twilio account.")
    def sync_twilio_account(self, info: strawberry.Info, id: strawberry.ID) -> ActionResult:
        """Reconcile numbers, caller IDs and SIP domains from Twilio.

        Routed through ``run_sync`` so the bridge telemetry
        (``last_sync_*``/``sync_error``) records console syncs too. A vendor
        failure is already projected onto the row by ``record_sync_error``;
        the in-band result repeats only the operator-safe fact — raw SDK text
        carries the Account SID and never crosses this boundary.
        """

        account = authorized_action_target(info, TwilioAccount, id, "write")
        try:
            landed = account.run_sync(now=timezone.now())
        except IntegrationError as error:
            return ActionResult(ok=False, message=error.public_message)
        except Exception:  # noqa: BLE001 — logged by record_sync_error; no vendor text in band.
            logger.exception("Twilio account sync failed for %s", account.pk)
            return ActionResult(ok=False, message="Twilio sync failed; see the account's sync status.")
        return ActionResult(ok=True, message=f"Synced. {landed} new row(s).")

    @strawberry.mutation
    @action_guard("Could not start the caller ID validation.", errors=(IntegrationError,))
    def validate_twilio_caller_id(self, info: strawberry.Info, id: strawberry.ID) -> ActionResult:
        """Start Twilio's phone verification for one caller ID."""

        caller_id = authorized_action_target(info, OutgoingCallerId, id, "write")
        code = caller_id.start_validation()
        message = f"Validation started. Enter code {code} when called." if code else "Validation started."
        return ActionResult(ok=True, message=message)

    @strawberry.mutation
    @action_guard("Could not create the messaging channel.")
    def create_twilio_messaging_channel(
        self,
        info: strawberry.Info,
        account_id: strawberry.ID,
        name: str,
        from_number: str,
        whatsapp: bool = False,
    ) -> ActionResult:
        """Create the SMS/WhatsApp messaging channel for one sending number."""

        account = authorized_action_target(info, TwilioAccount, account_id, "write")
        create_twilio_messaging_channel(
            session_user(info),
            account=account,
            name=name,
            from_number=from_number,
            whatsapp=whatsapp,
        )
        return ActionResult(ok=True, message="Messaging channel created.")


_RESOURCES = (
    _ACCOUNT_RESOURCE,
    _NUMBER_RESOURCE,
    _EXTENSION_RESOURCE,
    _CALLFLOW_RESOURCE,
    _CALLFLOW_CHOICE_RESOURCE,
    _CALLER_ID_RESOURCE,
    _SIP_DOMAIN_RESOURCE,
)

_NODES = (
    TwilioAccountType,
    TwilioNumberType,
    TwilioExtensionType,
    TwilioCallflowType,
    TwilioCallflowChoiceType,
    TwilioOutgoingCallerIdType,
    TwilioSipDomainType,
    TwilioClientTokenType,
)


schemas = {
    "console": {
        "type_extensions": [TwilioVoiceUserFields],
        "query": [resource.query for resource in _RESOURCES],
        "mutation": [
            *[resource.mutation for resource in _RESOURCES],
            ConnectTwilioMutation,
        ],
        "types": [
            *_NODES,
            *[type_ for resource in _RESOURCES for type_ in resource.types],
        ],
    },
}

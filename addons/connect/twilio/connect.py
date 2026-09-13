"""Twilio account and messaging-channel connection services.

Network preflight before persistence, the framework's connect-flow shape: the
vendor probe runs outside ``system_context`` and any transaction so a rejected
credential leaves no rows and holds no lock; the credential and its rows then
commit atomically.
"""

from __future__ import annotations

from typing import Any

from connect.twilio.backend import TwilioAccountBackend, TwilioMessagingBackend
from django.apps import apps
from django.db import transaction
from rebac import system_context

from angee.integrate.credentials import CredentialKind


def create_twilio_account(
    user: Any,
    *,
    name: str,
    account_sid: str,
    auth_token: str,
    webhook_base_url: str = "",
) -> Any:
    """Probe the Twilio credentials, then persist the connected account."""

    sid = str(account_sid).strip()
    token = str(auth_token).strip()
    display_name = str(name).strip() or "Twilio"
    if not sid or not token:
        raise ValueError("A Twilio Account SID and Auth Token are required.")

    # The SDK call stays outside system_context and any transaction: failed
    # auth must leave no credential/account rows and hold no database lock.
    try:
        TwilioAccountBackend.client_class(sid, token).balance.fetch()
    except Exception as error:  # noqa: BLE001 — vendor text stays out of the operator message.
        raise ValueError("Twilio rejected the Account SID or Auth Token.") from error

    credential_model = apps.get_model("integrate", "Credential")
    account_model = apps.get_model("twilio", "TwilioAccount")
    vendor_model = apps.get_model("integrate", "Vendor")
    config: dict[str, Any] = {}
    if webhook_base_url:
        config["webhook_base_url"] = str(webhook_base_url).strip()
    with system_context(reason="connect.twilio.create_account"), transaction.atomic():
        credential = credential_model.objects.create_local_credential(
            user,
            kind=CredentialKind.BASIC_AUTH,
            name=f"Twilio — {display_name}",
            material={"username": sid, "password": token},
        )
        account = account_model.objects.create(
            vendor=vendor_model.objects.seeded("twilio"),
            owner=user,
            display_name=display_name,
            created_by_id=user.pk,
            config=config,
        )
        account.connect(credential=credential)
    return account


def create_twilio_messaging_channel(
    user: Any,
    *,
    account: Any,
    name: str,
    from_number: str,
    whatsapp: bool = False,
) -> Any:
    """Create the messaging channel that sends and receives as ``from_number``.

    Messages stay owned by ``angee.messaging``; the channel reuses the
    account's credential, so there is exactly one copy of the secret.
    """

    number = str(from_number).strip()
    if not number.startswith("+"):
        raise ValueError("The sending number must be E.164 (+ followed by digits).")
    channel_model = apps.get_model("messaging", "Channel")
    with system_context(reason="connect.twilio.create_channel"), transaction.atomic():
        channel = channel_model.objects.create_disconnected(
            user,
            name=str(name).strip() or number,
            backend_class=TwilioMessagingBackend.key,
            config={"from_number": number, "whatsapp": bool(whatsapp)},
        )
        channel.connect(credential=account.credential)
    return channel

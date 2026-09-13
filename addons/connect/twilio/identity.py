"""Console-safe wire→neutral mapping for inbound Twilio messages.

Pure functions from a webhook form onto the messaging seam DTOs; no model
imports, no queries — the same split the framework's Slack bridge keeps
(``messaging_integrate_slack.identity``). Thread identity is the external
peer's number, so every SMS/WhatsApp conversation with one contact lands in
one thread per channel.
"""

from __future__ import annotations

from typing import Any

from angee.messaging.backends import ParsedHandle, ParsedMessage, ParsedThread, body_part

_WHATSAPP_PREFIX = "whatsapp:"


def strip_channel_prefix(value: str) -> tuple[str, bool]:
    """Return ``(number, is_whatsapp)`` for one wire endpoint value."""

    value = (value or "").strip()
    if value.startswith(_WHATSAPP_PREFIX):
        return value[len(_WHATSAPP_PREFIX) :], True
    return value, False


def parsed_message_from_sms(params: Any) -> ParsedMessage | None:
    """Map one inbound message webhook form onto a neutral ``ParsedMessage``.

    Returns ``None`` when the form carries no message identity. Media bodies
    are a staged follow-up (fetching them needs the account credentials); the
    text body ingests today.
    """

    external_id = str(params.get("MessageSid", params.get("SmsSid", "")) or "")
    if not external_id:
        return None
    sender, from_whatsapp = strip_channel_prefix(str(params.get("From", "") or ""))
    recipient, to_whatsapp = strip_channel_prefix(str(params.get("To", "") or ""))
    platform = "whatsapp" if from_whatsapp or to_whatsapp else "phone"
    body = str(params.get("Body", "") or "")
    return ParsedMessage(
        external_id=external_id,
        platform=platform,
        direction="inbound",
        sender=ParsedHandle(platform=platform, value=sender),
        thread=ParsedThread(external_id=sender, modality="direct", metadata={"peer": sender}),
        body=body_part(text=body),
        metadata={"recipient": recipient},
    )

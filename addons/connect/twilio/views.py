"""Twilio webhook endpoints.

Thin by contract: each view resolves its account (or the routing row that
names one), verifies the ``X-Twilio-Signature`` through the account backend,
then dispatches to the owning model verb under ``system_context`` — the
webhook caller is Twilio, not a session principal. TwiML answers go back as
``text/xml``; status-only callbacks answer 204.
"""

from __future__ import annotations

from typing import Any

from connect.twilio.identity import parsed_message_from_sms, strip_channel_prefix
from django.apps import apps
from django.db import transaction
from django.http import (
    HttpRequest,
    HttpResponse,
    HttpResponseForbidden,
    HttpResponseNotFound,
)
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rebac import system_context

from twilio.twiml.voice_response import VoiceResponse

_REASON = "connect.twilio.webhook"


def _twiml(xml: str) -> HttpResponse:
    """Return one TwiML document response."""

    return HttpResponse(xml, content_type="text/xml")


def _reject_twiml() -> HttpResponse:
    """Answer an unauthenticated voice webhook with a spoken rejection."""

    response = VoiceResponse()
    response.say("Invalid request.")
    response.hangup()
    return _twiml(str(response))


def _account_for(sqid: str) -> Any | None:
    """Resolve one Twilio account by public id, elevated (no session here)."""

    account_model = apps.get_model("twilio", "TwilioAccount")
    with system_context(reason=_REASON):
        return account_model._base_manager.filter(sqid=sqid).select_related("credential").first()


@csrf_exempt
@require_POST
def voice(request: HttpRequest, account_sqid: str) -> HttpResponse:
    """Answer an inbound call to one of the account's numbers."""

    account = _account_for(account_sqid)
    with system_context(reason=_REASON):
        if account is None or not account.verify_webhook(request):
            return _reject_twiml()
        account.record_call_event(request.POST)
        called, _whatsapp = strip_channel_prefix(str(request.POST.get("Called", request.POST.get("To", "")) or ""))
        number = (
            apps.get_model("twilio", "Number")
            ._base_manager.filter(account=account, phone_number=called, is_ignored=False)
            .first()
        )
        if number is None:
            response = VoiceResponse()
            response.say("Number not found. Goodbye!")
            response.hangup()
            return _twiml(str(response))
        return _twiml(number.route_call(request.POST))


@csrf_exempt
@require_POST
def domain(request: HttpRequest, account_sqid: str) -> HttpResponse:
    """Route an outbound call placed by a registered SIP endpoint or client."""

    account = _account_for(account_sqid)
    with system_context(reason=_REASON):
        if account is None or not account.verify_webhook(request):
            return _reject_twiml()
        account.record_call_event(request.POST)
        raw_to = str(request.POST.get("To", "") or "")
        host = raw_to.partition("@")[2] if "@" in raw_to else ""
        subdomain = host.split(".", 1)[0] if host else ""
        domain_model = apps.get_model("twilio", "SipDomain")
        sip_domain = domain_model._base_manager.filter(account=account, subdomain=subdomain).first()
        if sip_domain is None:
            sip_domain = domain_model._base_manager.filter(account=account).order_by("pk").first()
        if sip_domain is None:
            return _reject_twiml()
        return _twiml(sip_domain.route_call(request.POST))


@csrf_exempt
@require_POST
def app_voice(request: HttpRequest, account_sqid: str) -> HttpResponse:
    """Route an outgoing call the Voice SDK web phone placed.

    Twilio executes the account's voice application when a web client
    connects; the dialed value arrives in ``To`` and routes through the
    account's shared dialed-value core.
    """

    account = _account_for(account_sqid)
    with system_context(reason=_REASON):
        if account is None or not account.verify_webhook(request):
            return _reject_twiml()
        account.record_call_event(request.POST)
        return _twiml(account.route_dialed(str(request.POST.get("To", "") or ""), request.POST))


@csrf_exempt
@require_POST
def status(request: HttpRequest, account_sqid: str) -> HttpResponse:
    """Record a call status callback into the shared ledger."""

    account = _account_for(account_sqid)
    with system_context(reason=_REASON):
        if account is None or not account.verify_webhook(request):
            return HttpResponseForbidden()
        account.record_call_event(request.POST)
    return HttpResponse(status=204)


@csrf_exempt
@require_POST
def dial_action(request: HttpRequest, account_sqid: str, voice_user_sqid: str) -> HttpResponse:
    """Advance the ring-order walk from a ``<Dial action>`` callback."""

    account = _account_for(account_sqid)
    with system_context(reason=_REASON):
        if account is None or not account.verify_webhook(request):
            return _reject_twiml()
        account.record_call_event(request.POST)
        voice_user = (
            apps.get_model("connect", "VoiceUser")._base_manager.filter(sqid=voice_user_sqid).first()
        )
        if voice_user is None:
            return _reject_twiml()
        try:
            step = int(request.GET.get("step", "0"))
        except ValueError:
            step = 0
        return _twiml(voice_user.twilio_dial_action(account, step, request.POST))


@csrf_exempt
@require_POST
def gather(request: HttpRequest, callflow_sqid: str) -> HttpResponse:
    """Route an IVR gather result to the chosen extension."""

    with system_context(reason=_REASON):
        callflow = (
            apps.get_model("twilio", "Callflow")
            ._base_manager.filter(sqid=callflow_sqid)
            .select_related("account", "account__credential")
            .first()
        )
        if callflow is None or not callflow.account.verify_webhook(request):
            return _reject_twiml()
        return _twiml(callflow.gather_action(request.POST))


@csrf_exempt
@require_POST
def recording_status(request: HttpRequest, account_sqid: str) -> HttpResponse:
    """Register a finished call recording."""

    account = _account_for(account_sqid)
    with system_context(reason=_REASON):
        if account is None or not account.verify_webhook(request):
            return HttpResponseForbidden()
        account.record_recording_event(request.POST)
    return HttpResponse(status=204)


@csrf_exempt
@require_POST
def voicemail_status(request: HttpRequest, account_sqid: str) -> HttpResponse:
    """Store a finished voicemail recording on its call."""

    account = _account_for(account_sqid)
    with system_context(reason=_REASON):
        if account is None or not account.verify_webhook(request):
            return HttpResponseForbidden()
        account.record_voicemail_event(request.POST)
    return HttpResponse(status=204)


@csrf_exempt
@require_POST
def callerid_status(request: HttpRequest, account_sqid: str) -> HttpResponse:
    """Apply a caller-ID verification result."""

    account = _account_for(account_sqid)
    with system_context(reason=_REASON):
        if account is None or not account.verify_webhook(request):
            return HttpResponseForbidden()
        apps.get_model("twilio", "OutgoingCallerId").record_validation_status(account, request.POST)
    return HttpResponse(status=204)


@csrf_exempt
@require_POST
def sms(request: HttpRequest, account_sqid: str) -> HttpResponse:
    """Ingest an inbound SMS/WhatsApp message through the messaging owner."""

    account = _account_for(account_sqid)
    with system_context(reason=_REASON):
        if account is None or not account.verify_webhook(request):
            return HttpResponseForbidden()
        parsed = parsed_message_from_sms(request.POST)
        if parsed is None:
            return HttpResponse(status=204)
        channel = _channel_for_number(account, str(parsed.metadata.get("recipient", "") or ""))
        if channel is None:
            return HttpResponseNotFound("No Twilio messaging channel owns this number.")
        message_model = apps.get_model("messaging", "Message")
        with transaction.atomic():
            message_model.objects.ingest([parsed], channel=channel, quote_edges=False)
    # Twilio expects an (empty) TwiML answer on the message webhook.
    return _twiml("<?xml version=\"1.0\" encoding=\"UTF-8\"?><Response/>")


@csrf_exempt
@require_POST
def sms_status(request: HttpRequest, account_sqid: str) -> HttpResponse:
    """Record an outbound message delivery status."""

    account = _account_for(account_sqid)
    with system_context(reason=_REASON):
        if account is None or not account.verify_webhook(request):
            return HttpResponseForbidden()
        vendor_sid = str(request.POST.get("MessageSid", "") or "")
        wire_status = str(request.POST.get("MessageStatus", request.POST.get("SmsStatus", "")) or "")
        if vendor_sid and wire_status in ("failed", "undelivered"):
            # Messaging settled the provider SID under its delivery claim;
            # scoping to the verified account's credential keeps one account's
            # webhook from touching another account's (or vendor's) messages.
            message_model = apps.get_model("messaging", "Message")
            message = (
                message_model._base_manager.filter(
                    external_id=vendor_sid,
                    channel__credential_id=account.credential_id,
                )
                .order_by("pk")
                .first()
            )
            if message is not None:
                message.status = message_model.MessageStatus.FAILED
                message.save(update_fields=["status", "updated_at"])
    return HttpResponse(status=204)


def _channel_for_number(account: Any, recipient: str) -> Any | None:
    """Return the verified account's channel owning ``recipient`` as its number."""

    if not recipient:
        return None
    channel_model = apps.get_model("messaging", "Channel")
    return (
        channel_model._base_manager.filter(
            backend_class="twilio",
            config__from_number=recipient,
            credential_id=account.credential_id,
        )
        .order_by("pk")
        .first()
    )

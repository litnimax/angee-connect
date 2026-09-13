"""Settings fragments contributed when the Twilio provider addon is installed."""

from __future__ import annotations

SETTINGS = {
    # The click-to-call provider key voice users may select.
    "CONNECT_TELEPHONY_BACKEND_CLASSES.twilio": "connect.twilio.backend.TwilioTelephonyBackend",
    # The account bridge's own (single-key) implementation registry.
    "CONNECT_TWILIO_BACKEND_CLASSES": {
        "twilio": "connect.twilio.backend.TwilioAccountBackend",
    },
    # SMS/WhatsApp as a messaging channel backend — messages stay owned by
    # angee.messaging; this addon is only their transport.
    "ANGEE_CHANNEL_BACKEND_CLASSES.twilio": "connect.twilio.backend.TwilioMessagingBackend",
}

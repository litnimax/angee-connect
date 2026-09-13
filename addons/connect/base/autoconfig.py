"""Composable settings contributed by the Connect base addon."""

from __future__ import annotations

SETTINGS = {
    # Provider registries stay non-empty via the null objects so the
    # ImplClassField enums always have a selectable value; provider addons
    # contribute their keys with a yamlconf dotted key, e.g.
    # ``"CONNECT_TELEPHONY_BACKEND_CLASSES.twilio"`` from ``connect.twilio``.
    "CONNECT_TELEPHONY_BACKEND_CLASSES": {
        "none": "connect.base.backends.NoneTelephonyBackend",
    },
    "CONNECT_TRANSCRIPTION_BACKEND_CLASSES": {
        "none": "connect.base.backends.NoneTranscriptionBackend",
    },
    # The deployment's transcription selection (a row-less impl key); the
    # ``none`` default stores recordings without analysis.
    "CONNECT_TRANSCRIPTION_BACKEND": "none",
    "CELERY_BEAT_SCHEDULE:append": {
        "connect.transcribe_recordings": {
            "task": "connect.transcribe_recordings",
            "schedule": 120.0,
        },
    },
}

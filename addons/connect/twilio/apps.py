"""Django config for the Twilio provider addon."""

from __future__ import annotations

from django.apps import AppConfig


class TwilioConfig(AppConfig):
    """Source app manifest for the Twilio provider models."""

    default = True
    name = "connect.twilio"
    label = "twilio"
    compose_urls = "connect.twilio.urls"

    def ready(self) -> None:
        """Wire the addon-owned derived-column receivers."""

        super().ready()
        from connect.twilio import signals

        signals.connect()

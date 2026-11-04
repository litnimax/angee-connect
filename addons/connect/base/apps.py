"""Django config for the Connect base addon."""

from __future__ import annotations

from django.apps import AppConfig


class ConnectConfig(AppConfig):
    """Source app manifest for the provider-agnostic telephony core."""

    default = True
    name = "connect.base"
    label = "connect"
    compose_urls = "connect.base.urls"

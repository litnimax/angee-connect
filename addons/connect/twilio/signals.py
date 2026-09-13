"""Signal receivers keeping Twilio-derived columns honest on delete paths.

Instance ``save()``/``delete()`` overrides do not run on cascade or bulk
queryset deletes, so the extension→user denormalized-number maintenance that
must survive those paths lives here (the framework's derived-column rule).
"""

from __future__ import annotations

from typing import Any

from django.apps import apps
from django.db.models.signals import post_delete
from rebac import system_context


def connect() -> None:
    """Wire the Twilio-owned receivers onto the composed runtime models."""

    post_delete.connect(
        _clear_extension_stamp,
        sender=apps.get_model("twilio", "Extension"),
        dispatch_uid="connect.twilio.clear_extension_stamp",
    )


def _clear_extension_stamp(sender: Any, instance: Any, **kwargs: Any) -> None:
    """Drop the owner's denormalized extension number when its extension dies."""

    del sender, kwargs
    if instance.voice_user_id is None:
        return
    voice_user_model = apps.get_model("connect", "VoiceUser")
    with system_context(reason="connect.twilio.clear_extension_stamp"):
        voice_user_model._base_manager.filter(
            pk=instance.voice_user_id, twilio_extension_number=instance.number
        ).update(twilio_extension_number="")

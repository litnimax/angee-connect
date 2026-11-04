"""Authenticated media proxy for call recordings.

Provider recording URLs require vendor API credentials the browser must never
see; this view authorizes the recording read through REBAC, asks the
registered telephony backends for host-scoped credentials
(:meth:`~connect.base.backends.TelephonyBackend.media_auth`), and streams the
audio through the framework's SSRF-pinned outbound client. A failed upstream
fetch answers 502 with a log line — the audio element itself only ever shows a
zero-second recording, so the log is where the cause can appear.
"""

from __future__ import annotations

import logging

from django.apps import apps
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound
from django.views.decorators.http import require_GET


logger = logging.getLogger(__name__)

@require_GET
def recording_audio(request: HttpRequest, sqid: str) -> HttpResponse:
    """Stream one recording's audio to an authorized session user."""

    if not request.user.is_authenticated:
        return HttpResponse(status=401)
    recording_model = apps.get_model("connect", "Recording")
    recording = (
        recording_model.objects.with_actor(request.user).filter(sqid=sqid).select_related("leg").first()
    )
    if recording is None or not recording.media_url:
        return HttpResponseNotFound()

    try:
        content = recording.download_audio()
    except Exception as error:  # noqa: BLE001 - upstream failures answer 502.
        logger.warning("Recording %s media fetch failed: %s", recording.pk, error)
        return HttpResponse(status=502)
    proxied = HttpResponse(content, content_type="audio/wav")
    proxied["Content-Disposition"] = f'inline; filename="{sqid}.wav"'
    return proxied

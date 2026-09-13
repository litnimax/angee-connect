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

import base64
import logging

from django.apps import apps
from django.http import HttpRequest, HttpResponse, HttpResponseNotFound
from django.views.decorators.http import require_GET

from angee.integrate.http import HttpClient

logger = logging.getLogger(__name__)

_MEDIA_CAP_BYTES = 50 * 1024 * 1024
"""Upper bound for one proxied recording download."""


@require_GET
def recording_audio(request: HttpRequest, sqid: str) -> HttpResponse:
    """Stream one recording's audio to an authorized session user."""

    if not request.user.is_authenticated:
        return HttpResponse(status=401)
    recording_model = apps.get_model("connect", "Recording")
    recording = recording_model.objects.with_actor(request.user).filter(sqid=sqid).first()
    if recording is None or not recording.media_url:
        return HttpResponseNotFound()

    headers: dict[str, str] = {}
    voice_user_model = apps.get_model("connect", "VoiceUser")
    for backend_class in voice_user_model.telephony_backend_classes():
        auth = backend_class.media_auth(recording.media_url)
        if auth is not None:
            token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
            break

    try:
        response = HttpClient().get(recording.media_url, headers=headers or None, follow_redirects=True)
    except Exception as error:  # noqa: BLE001 — upstream failures answer 502, never a raw 500.
        logger.warning("Recording %s media fetch failed: %s", recording.pk, error)
        return HttpResponse(status=502)
    if response.status_code != 200:
        logger.warning(
            "Recording %s media fetch answered %s (credentials sent: %s)",
            recording.pk,
            response.status_code,
            bool(headers),
        )
        return HttpResponse(status=502)
    content = response.content[:_MEDIA_CAP_BYTES]
    proxied = HttpResponse(content, content_type=response.headers.get("content-type", "audio/wav"))
    proxied["Content-Disposition"] = f'inline; filename="{sqid}.wav"'
    return proxied

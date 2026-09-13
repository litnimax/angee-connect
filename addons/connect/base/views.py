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
    recording = (
        recording_model.objects.with_actor(request.user).filter(sqid=sqid).select_related("leg").first()
    )
    if recording is None or not recording.media_url:
        return HttpResponseNotFound()

    headers: dict[str, str] = {}
    account = recording.leg.account if recording.leg is not None else None
    voice_user_model = apps.get_model("connect", "VoiceUser")
    for backend_class in voice_user_model.telephony_backend_classes():
        auth = backend_class.media_auth(recording.media_url, account=account)
        if auth is not None:
            token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode("ascii")
            headers["Authorization"] = f"Basic {token}"
            break

    try:
        # The streamed, budgeted read is owned by integrate's HttpClient; None
        # means the upstream failed or overflowed the cap.
        content = HttpClient().download_capped(
            recording.media_url,
            cap=_MEDIA_CAP_BYTES,
            headers=headers or None,
            follow_redirects=True,
        )
    except Exception as error:  # noqa: BLE001 — upstream failures answer 502, never a raw 500.
        logger.warning("Recording %s media fetch failed: %s", recording.pk, error)
        return HttpResponse(status=502)
    if content is None:
        logger.warning(
            "Recording %s media fetch failed or overflowed the cap (credentials sent: %s)",
            recording.pk,
            bool(headers),
        )
        return HttpResponse(status=502)
    proxied = HttpResponse(content, content_type="audio/wav")
    proxied["Content-Disposition"] = f'inline; filename="{sqid}.wav"'
    return proxied

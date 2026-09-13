"""Background jobs owned by the Connect base addon."""

from __future__ import annotations

import logging
from typing import Any

from celery import shared_task
from django.apps import apps
from django.conf import settings
from rebac import system_context

from angee.base.impl import resolve_impl_class
from angee.jobs.locks import LockKey, task_lock

from connect.base.backends import TranscriptionBackend

logger = logging.getLogger(__name__)

_TRANSCRIBE_BATCH = 20
"""Recordings drained per tick; the two-minute beat catches up on backlog."""


@shared_task(name="connect.transcribe_recordings")
def transcribe_recordings(**kwargs: Any) -> int:
    """Analyze pending recordings out of the webhook request path.

    Single-attempt semantics per recording: success and failure both clear the
    queue flag (recorded via ``Recording.set_analysis``), so one bad audio file
    never loops through the paid inference call. Accepts a scheduler-supplied
    ``timestamp`` kwarg per the jobs convention.
    """

    del kwargs
    backend_key = str(getattr(settings, "CONNECT_TRANSCRIPTION_BACKEND", "none"))
    backend_class = resolve_impl_class(
        "CONNECT_TRANSCRIPTION_BACKEND_CLASSES", backend_key, TranscriptionBackend
    )
    backend = backend_class()
    recording_model = apps.get_model("connect", "Recording")
    processed = 0
    with task_lock(LockKey("connect-transcribe", ())) as acquired:
        if not acquired:
            return 0
        with system_context(reason="connect.transcribe_recordings"):
            pending = list(
                recording_model.objects.transcription_pending().order_by("pk")[:_TRANSCRIBE_BATCH]
            )
        for recording in pending:
            try:
                transcript, summary = backend.transcribe(recording)
            except Exception as error:  # noqa: BLE001 — one failure must not block the batch.
                logger.warning("Transcription failed for recording %s: %s", recording.pk, error)
                with system_context(reason="connect.transcribe_recordings"):
                    recording.set_analysis("", "", error=str(error)[:512])
                continue
            with system_context(reason="connect.transcribe_recordings"):
                recording.set_analysis(transcript, summary)
            processed += 1
    return processed

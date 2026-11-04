"""Background jobs owned by the Connect base addon."""

from __future__ import annotations

import logging
from typing import Any

from angee.base.implementations import resolve_impl_class
from angee.jobs.locks import LockKey, task_lock
from celery import shared_task
from connect.base.backends import TranscriptionBackend
from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from rebac import system_context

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
    if backend_key == "none":
        return 0
    backend_class = resolve_impl_class(
        TranscriptionBackend, backend_key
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
                message = " ".join(error.messages) if isinstance(error, ValidationError) else "Analysis failed. Check the inference provider and retry."
                with system_context(reason="connect.transcribe_recordings"):
                    recording.set_analysis(recording.transcript, recording.summary, error=message[:512])
                continue
            with system_context(reason="connect.transcribe_recordings"):
                recording.set_analysis(transcript, summary)
            processed += 1
    return processed

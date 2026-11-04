"""Telephony provider contract — the seams every provider addon implements.

`connect.base` owns the shared call ledger; a provider addon (``connect.twilio``,
…) owns its transport end to end: webhooks, vendor API calls, dialplan
rendering, and per-user endpoint configuration. The two halves meet here:

- **Inbound**: the provider maps its webhook payload into a neutral
  :class:`LegEvent` and calls ``CallLeg.objects.record_event`` followed by
  ``Call.objects.record_leg_event`` — the only two write verbs of the ledger.
- **Outbound and lookups**: :class:`TelephonyBackend` is the per-user provider
  selection (``VoiceUser.originate_backend``, an ``ImplClassField`` over
  ``CONNECT_TELEPHONY_BACKEND_CLASSES``); providers implement click-to-call,
  media-proxy credentials, URI→user resolution and runtime recording control.

The :class:`NoneTelephonyBackend` null object keeps the registry non-empty when
no provider addon is installed, mirroring messaging's ``manual`` channel
backend. :class:`TranscriptionBackend` is the equivalent row-less seam for
recording analysis (``CONNECT_TRANSCRIPTION_BACKEND`` selects the key).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from angee.base.implementations import ImplBase
from django.core.exceptions import ValidationError

if TYPE_CHECKING:
    from django.db import models


@dataclass(frozen=True)
class LegEvent:
    """One provider call-leg event, neutral of the vendor wire format.

    ``external_id`` is the provider's leg identifier and the idempotency key of
    ``CallLeg.objects.record_event`` (unique within the provider account).
    ``technical_direction`` uses the ledger vocabulary (``inbound`` /
    ``outbound_api`` / ``outbound_dial``); the provider's mapper owns the
    translation from its own wire values, so vendor names never leak into the
    ledger. ``caller_voice_user_id`` / ``called_voice_user_id`` are optional
    hints for legs the provider already resolved (a click-to-call leg it
    created itself); unset values fall back to URI/extension resolution.
    """

    external_id: str
    caller: str = ""
    called: str = ""
    to: str = ""
    technical_direction: str = ""
    status: str = ""
    duration: int | None = None
    medium: str = ""
    parent_external_id: str = ""
    caller_voice_user_id: int | None = None
    called_voice_user_id: int | None = None


class TelephonyBackend(ImplBase):
    """One telephony provider bound to a :class:`~connect.base.models.VoiceUser`.

    Selected per user by ``VoiceUser.originate_backend``; provider addons
    contribute their key through a one-line ``autoconfig.py``
    (``"CONNECT_TELEPHONY_BACKEND_CLASSES.<key>": "<dotted.path>"``). Instance
    hooks receive the bound user; classmethod hooks are provider-wide lookups
    the ledger uses while resolving webhook events.
    """

    registry_setting = "CONNECT_TELEPHONY_BACKEND_CLASSES"
    category = "telephony"
    label = "Telephony"
    icon = "phone"

    extension_number_field: ClassVar[str] = ""
    """Donor field on ``VoiceUser`` holding this provider's extension number.

    Empty when the provider has no extension plan. ``VoiceUser`` lookups
    (``get_by_extension`` and channel number parsing) iterate the registered
    backends' declarations instead of a hardcoded field list.
    """

    def __init__(self, voice_user: models.Model) -> None:
        """Bind this backend to the voice user it acts for."""

        self.voice_user = voice_user

    def originate(
        self,
        number: str,
        *,
        partner: models.Model | None = None,
        record: bool | None = None,
        whatsapp: bool = False,
    ) -> models.Model:
        """Place a click-to-call from the bound user to ``number``.

        Returns the pre-created outbound :class:`~connect.base.models.CallLeg`
        so callers can surface the ledger row immediately. ``record`` defaults
        to the user's own ``record_calls`` flag.
        """

        raise NotImplementedError(f"{type(self).__name__} must implement originate().")

    @classmethod
    def media_auth(cls, media_url: str, *, account: models.Model | None = None) -> tuple[str, str] | None:
        """Return ``(username, password)`` for fetching provider-hosted media.

        The recording media proxy asks each backend, passing the recording's
        own provider ``account`` when the ledger knows it; ``None`` means this
        provider does not authenticate that URL. Providers must scope the
        answer to their own media hosts so third-party storage URLs never
        receive vendor credentials.
        """

        del media_url, account
        return None

    @classmethod
    def user_for_uri(cls, uri: str) -> models.Model | None:
        """Resolve a provider endpoint URI (``sip:``/``client:``) to a voice user."""

        del uri
        return None

    def recording_state(self, leg: models.Model) -> dict[str, Any]:
        """Report live recording support/state for one active leg."""

        del leg
        return {"supported": False, "state": "off"}

    def start_recording(self, leg: models.Model) -> dict[str, Any]:
        """Start recording one active leg; unsupported by default."""

        del leg
        return {"supported": False, "state": "off"}

    def stop_recording(self, leg: models.Model) -> dict[str, Any]:
        """Stop recording one active leg; unsupported by default."""

        del leg
        return {"supported": False, "state": "off"}


class NoneTelephonyBackend(TelephonyBackend):
    """The null-object default: no provider is configured for this user.

    Keeps ``CONNECT_TELEPHONY_BACKEND_CLASSES`` non-empty when no provider
    addon is installed, so the ``ImplClassField`` enum is never empty and a new
    voice user always has a selectable value.
    """

    key = "none"
    label = "None"

    def originate(
        self,
        number: str,
        *,
        partner: models.Model | None = None,
        record: bool | None = None,
        whatsapp: bool = False,
    ) -> models.Model:
        """Refuse the call with the operator-actionable reason."""

        del number, partner, record, whatsapp
        raise ValidationError("No telephony provider is configured for this user.")


class TranscriptionBackend(ImplBase):
    """Row-less speech-to-text/summary seam drained by the transcription task.

    The deployment selects one key through the ``CONNECT_TRANSCRIPTION_BACKEND``
    setting; implementations register under
    ``CONNECT_TRANSCRIPTION_BACKEND_CLASSES``. ``connect.base`` ships only the
    ``none`` null object; ``connect.agents`` supplies audio/summary processing
    through the existing inference catalogue, so this addon never
    stores an inference API key of its own.
    """

    registry_setting = "CONNECT_TRANSCRIPTION_BACKEND_CLASSES"
    category = "transcription"
    label = "Transcription"
    icon = "captions"

    def transcribe(self, recording: models.Model) -> tuple[str, str]:
        """Return ``(transcript, summary)`` for one recording's audio."""

        raise NotImplementedError(f"{type(self).__name__} must implement transcribe().")


class NoneTranscriptionBackend(TranscriptionBackend):
    """The null-object default: recordings are stored without analysis."""

    key = "none"
    label = "None"

    def transcribe(self, recording: models.Model) -> tuple[str, str]:
        """Return empty analysis; the task records the skip and moves on."""

        del recording
        return "", ""

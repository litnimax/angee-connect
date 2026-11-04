"""Provider-agnostic call ledger: calls, legs, recordings, and voice users.

The capability with no prior Angee owner. Everything else the source platform
carried is composed from its Angee owner instead: messages ride
``angee.messaging`` (providers contribute channel backends), contacts and
phone-number normalization ride ``angee.parties``, provider credentials ride
``angee.integrate``, background work rides ``angee.jobs``, and live console
updates ride the standard ``changes`` subscriptions.

Write path: provider webhooks map their payload into a neutral
:class:`~connect.base.backends.LegEvent`, then call the only two ledger verbs —
:meth:`CallLegManager.record_event` (idempotent per-leg upsert) and
:meth:`CallManager.record_leg_event` (call assembly). Both run elevated: the
webhook identity is a service principal, and read access is granted through the
``participant`` REBAC relation the assembly writes as users land on a call.
"""

from __future__ import annotations

import base64
import re
from typing import Any

from angee.base.fields.implementation import ImplClassField
from angee.base.fields.state import StateField
from angee.base.managers import AngeeManager
from angee.base.models.audit import AuditMixin
from angee.base.models.base import AngeeModel
from angee.base.models.identity import SqidMixin
from angee.base.querysets import AngeeQuerySet
from angee.messaging.models import ThreadedModelMixin
from angee.integrate.http import HttpClient
from connect.base.backends import LegEvent, TelephonyBackend
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, models, transaction
from rebac import RelationshipTuple, system_context, to_object_ref, write_relationships
from rebac.actors import to_subject_ref


class ConnectSettings(SqidMixin, AuditMixin, AngeeModel, concrete=True):
    """One administrator-managed policy for automatic recorded-call analysis."""

    sqid_prefix = "cst_"
    singleton = models.PositiveSmallIntegerField(default=1, unique=True, editable=False)
    enable_transcription = models.BooleanField(default=True)
    enable_summary = models.BooleanField(default=True)
    summary_prompt = models.TextField(default="Summarize the call in speaker's language")

    class Meta:
        abstract = True
        verbose_name_plural = "Connect settings"
        rebac_resource_type = "connect/settings"
        constraints = [models.CheckConstraint(condition=models.Q(singleton=1), name="connect_settings_singleton")]

    def __str__(self) -> str:
        return "Connect Settings"

    @classmethod
    def current(cls) -> Any:
        """Read the shared processing policy, creating defaults on first use."""
        with system_context(reason="connect.settings.current"):
            policy, _ = cls.objects.get_or_create(singleton=1)
        return policy


class CallStatus(models.TextChoices):
    """Normalized call/leg status vocabulary shared by every provider.

    Provider mappers translate their wire values into these tokens; vendor
    status names never enter the ledger.
    """

    QUEUED = "queued", "Queued"
    RINGING = "ringing", "Ringing"
    IN_PROGRESS = "in_progress", "In Progress"
    COMPLETED = "completed", "Completed"
    BUSY = "busy", "Busy"
    FAILED = "failed", "Failed"
    NO_ANSWER = "no_answer", "No Answer"
    CANCELED = "canceled", "Canceled"


TERMINAL_CALL_STATUSES = frozenset(
    {
        CallStatus.COMPLETED,
        CallStatus.BUSY,
        CallStatus.FAILED,
        CallStatus.NO_ANSWER,
        CallStatus.CANCELED,
    }
)
"""Statuses after which a leg can no longer change; a call whose legs are all
terminal logs its chatter note exactly once."""


class CallMedium(models.TextChoices):
    """The network a call rides on."""

    PHONE = "phone", "Phone"
    WHATSAPP = "whatsapp", "WhatsApp"


_URI_RE = re.compile(
    r"^(?=(?:sip:|client:|[^@:;?]+@))(?:(?:sip|client):)?(?P<user>[^@:;?]+)(?:@(?P<host>[^;?]+))?",
    re.IGNORECASE,
)
"""Agent URIs require a scheme or host; browser identities may omit the host."""

_WHATSAPP_PREFIX = "whatsapp:"


class VoiceUserQuerySet(AngeeQuerySet[Any]):
    """REBAC-scoped voice-user queryset."""

    def active(self) -> VoiceUserQuerySet:
        """Return only active voice profiles."""

        return self.filter(active=True)


class VoiceUserManager(AngeeManager.from_queryset(VoiceUserQuerySet)):  # type: ignore[misc]
    """Lookups that span every installed telephony provider."""

    def get_by_extension(self, number: str) -> models.Model | None:
        """Return the voice user owning ``number`` on any provider's plan.

        Iterates the registered backends' ``extension_number_field`` donor
        declarations, so the lookup works with any combination of installed
        providers and never hardcodes a provider column.
        """

        fields = self.model.extension_number_fields()
        if not number or not fields:
            return None
        query = models.Q()
        for field_name in fields:
            query |= models.Q(**{field_name: number})
        return self.filter(query, active=True).first()

    def get_by_uri(self, uri: str) -> models.Model | None:
        """Resolve a provider endpoint URI to a voice user via the backend seam."""

        if not uri:
            return None
        for backend_class in self.model.telephony_backend_classes():
            user = backend_class.user_for_uri(uri)
            if user is not None:
                return user
        return None


class VoiceUser(SqidMixin, AuditMixin, AngeeModel, concrete=True):
    """Per-agent voice profile: call preferences plus the provider selection.

    One row per platform user. Provider-specific endpoint facts (extension,
    SIP flags, caller IDs, domains) are contributed by provider addons through
    ``extends="connect.VoiceUser"`` same-row donors; this core owns only the
    provider-neutral preferences and the ``originate_backend`` dispatch choice.
    """

    sqid_prefix = "vus_"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="voice_user",
    )
    record_calls = models.BooleanField(default=True)
    voicemail_enabled = models.BooleanField(default=False)
    voicemail_prompt = models.TextField(blank=True, default="")
    missed_calls_notify = models.BooleanField(default=False)
    greeting_message = models.CharField(max_length=255, blank=True, default="")
    language = models.CharField(max_length=16, blank=True, default="en-US")
    """BCP-47 TTS locale for this user's spoken prompts."""
    voice = models.CharField(max_length=64, blank=True, default="")
    """Provider TTS voice name; empty selects the provider default."""
    active = models.BooleanField(default=True)
    originate_backend = ImplClassField(
        base_class=TelephonyBackend,
        default="none",
    )
    """Which provider handles this user's click-to-call."""

    objects = VoiceUserManager()

    class Meta:
        """Django model options for the voice-user profile."""

        abstract = True
        ordering = ("sqid",)
        rebac_resource_type = "connect/voiceuser"

    def __str__(self) -> str:
        """Return the owning user's readable identity."""

        return str(self.user)

    @property
    def backend(self) -> TelephonyBackend:
        """Return this user's selected telephony backend, bound to this row."""

        backend_class = self.get_originate_backend_impl()
        return backend_class(self)

    @classmethod
    def telephony_backend_classes(cls) -> tuple[type[TelephonyBackend], ...]:
        """Return every registered provider backend class, in key order."""

        field = cls._meta.get_field("originate_backend")
        return tuple(field.resolve_class(key) for key in field.registered_keys())

    @classmethod
    def extension_number_fields(cls) -> tuple[str, ...]:
        """Return the donor fields holding provider extension numbers."""

        return tuple(
            backend.extension_number_field
            for backend in cls.telephony_backend_classes()
            if backend.extension_number_field
        )

    def extension_number(self) -> str:
        """Return this user's first non-empty provider extension number."""

        for field_name in type(self).extension_number_fields():
            value = str(getattr(self, field_name, "") or "")
            if value:
                return value
        return ""

    def originate(
        self,
        number: str,
        *,
        partner: models.Model | None = None,
        whatsapp: bool = False,
    ) -> models.Model:
        """Place a click-to-call through this user's selected provider."""

        if not number:
            raise ValidationError("A destination number is required.")
        return self.backend.originate(number, partner=partner, whatsapp=whatsapp)


class CallQuerySet(AngeeQuerySet[Any]):
    """REBAC-scoped call queryset."""

    def in_progress(self) -> CallQuerySet:
        """Return calls that have not reached a terminal status."""

        return self.exclude(status__in=tuple(TERMINAL_CALL_STATUSES))


class CallManager(AngeeManager.from_queryset(CallQuerySet)):  # type: ignore[misc]
    """Owns call assembly from provider leg events."""

    def record_leg_event(self, leg: models.Model, error_data: dict[str, Any] | None = None) -> models.Model:
        """Create or update the call a leg belongs to; the assembly state machine.

        Called by provider adapters right after
        :meth:`CallLegManager.record_event`. Elevated and atomic: webhook
        callers are service principals and the row plus its REBAC participant
        grants commit together. The rules, preserved from the source platform:

        - the first leg creates the call and determines its ``direction``; a leg
          whose parent already has a call attaches to it, flipping the call to
          ``internal`` when both sides resolve to voice users;
        - ``status`` follows the newest leg, ``duration`` the first leg;
        - a click-to-call parent (``outbound_api``) takes its ``called`` from
          the child leg's real destination — the parent only ever dialed the
          agent's own endpoint;
        - the answering user is stamped when the call completes;
        - the chatter note is logged exactly once, when every leg is terminal.
        """

        with system_context(reason="connect.call.record_leg_event"), transaction.atomic():
            call = self._resolve_call(leg)
            # Re-read the assembly target under a backend-gated row lock:
            # concurrent leg callbacks (a parent and its <Dial> child ending
            # together is the normal end-of-call shape) must serialize here or
            # the last writer wins and the terminal note logs twice.
            call = self.model.system_queryset(lock=("self",)).get(pk=call.pk)
            legs = list(call.legs.order_by("pk"))
            if leg.pk not in {row.pk for row in legs}:
                legs.append(leg)
            first, newest = legs[0], legs[-1]

            already_terminal = call.is_terminal
            call.status = newest.status or call.status
            call.duration = first.duration or 0
            if first.technical_direction == CallLeg.TechnicalDirection.OUTBOUND_API:
                child_called = next((row.called_number for row in legs[1:] if row.called_number), "")
                if child_called:
                    call.called = child_called
            if call.status == CallStatus.COMPLETED and call.answered_voice_user_id is None:
                answered = first.called_voice_user
                if answered is not None:
                    call.answered_voice_user = answered
            if call.caller_voice_user_id is None:
                # Backfill: a webhook-first race can create the call before the
                # originator's leg event carries its voice-user hint.
                call.caller_voice_user_id = first.caller_voice_user_id
                if first.caller_voice_user_id is not None and call.direction != Call.CallDirection.INTERNAL:
                    call.direction = self._derive_direction(first)
            if call.partner_id is None:
                partner_id = next((row.partner_id for row in legs if row.partner_id), None)
                call.partner_id = partner_id
            if error_data:
                call.has_error = True
                call.error_code = str(error_data.get("code", "") or "")
                call.error_message = str(error_data.get("message", "") or "")
            call.save()

            self._link_participants(call, legs)
            if not already_terminal and call.is_terminal and all(row.is_terminal for row in legs):
                call.log_call()
        return call

    def _resolve_call(self, leg: models.Model) -> models.Model:
        """Return the call ``leg`` belongs to, creating or attaching as needed."""

        if leg.call_id is not None:
            return leg.call
        parent = leg.parent_leg
        call = parent.call if parent is not None and parent.call_id is not None else None
        if call is None:
            call = self.model(
                caller=leg.caller_number or leg.caller,
                called=leg.called_number or leg.called,
                direction=self._derive_direction(leg),
                medium=leg.medium or CallMedium.PHONE,
                status=leg.status or CallStatus.QUEUED,
                partner_id=leg.partner_id,
                caller_voice_user_id=leg.caller_voice_user_id,
            )
            call.save()
        elif call.caller_voice_user_id is not None and leg.called_voice_user_id is not None:
            # Both endpoints resolve to agents: an internal call between users.
            call.direction = Call.CallDirection.INTERNAL
        leg.call = call
        leg.save(update_fields=["call", "updated_at"])
        return call

    @staticmethod
    def _derive_direction(leg: models.Model) -> str:
        """Derive the call direction from its first leg.

        An API-originated leg is outgoing by definition; an inbound leg whose
        caller resolves to a voice user is an agent dialing out through the
        provider, anything else inbound is a customer calling in.
        """

        if leg.technical_direction == CallLeg.TechnicalDirection.OUTBOUND_API:
            return Call.CallDirection.OUTGOING
        if leg.technical_direction == CallLeg.TechnicalDirection.INBOUND:
            if leg.caller_voice_user_id is not None:
                return Call.CallDirection.OUTGOING
            return Call.CallDirection.INCOMING
        return Call.CallDirection.OUTGOING

    def _link_participants(self, call: models.Model, legs: list[models.Model]) -> None:
        """Accumulate dialed users on the call and grant participant read.

        The ``participant`` REBAC relation is the ledger's whole row-visibility
        story: a user reads exactly the calls they took part in, and admins
        read everything through the const admin arm.
        """

        called_ids = {row.called_voice_user_id for row in legs if row.called_voice_user_id is not None}
        called_ids -= set(call.called_voice_users.values_list("pk", flat=True))
        if called_ids:
            call.called_voice_users.add(*called_ids)

        voice_user_ids = {
            call.caller_voice_user_id,
            call.answered_voice_user_id,
            *{row.caller_voice_user_id for row in legs},
            *{row.called_voice_user_id for row in legs},
        } - {None}
        if not voice_user_ids:
            return
        voice_user_model = call._meta.apps.get_model("connect", "VoiceUser")
        users = [
            profile.user
            for profile in voice_user_model._base_manager.filter(pk__in=voice_user_ids).select_related("user")
        ]
        resource = to_object_ref(call)
        write_relationships(
            [
                RelationshipTuple(resource=resource, relation="participant", subject=to_subject_ref(user))
                for user in users
            ]
        )


class Call(SqidMixin, AuditMixin, ThreadedModelMixin, AngeeModel, concrete=True):
    """One logical call assembled from its provider legs.

    The user-facing ledger row: direction, endpoints, the resolved partner,
    duration, voicemail, and the durable analysis (``transcript``/``summary``
    survive recording deletion). Providers never write it directly — assembly
    is owned by :meth:`CallManager.record_leg_event`.
    """

    sqid_prefix = "call_"
    thread_create_log = False
    """Ledger rows arrive from webhooks; the call log note is the creation story."""

    class CallDirection(models.TextChoices):
        """Whose side initiated the call."""

        INCOMING = "incoming", "Incoming"
        OUTGOING = "outgoing", "Outgoing"
        INTERNAL = "internal", "Internal"

    caller = models.CharField(max_length=255, blank=True, default="")
    called = models.CharField(max_length=255, blank=True, default="")
    direction = StateField(choices_enum=CallDirection, default=CallDirection.OUTGOING)
    medium = StateField(choices_enum=CallMedium, default=CallMedium.PHONE)
    status = StateField(choices_enum=CallStatus, default=CallStatus.QUEUED)
    duration = models.PositiveIntegerField(default=0)
    """Talk time of the first leg, in seconds."""
    partner = models.ForeignKey(
        "parties.Party",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="connect_calls",
    )
    caller_voice_user = models.ForeignKey(
        "connect.VoiceUser",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="calls_placed",
    )
    answered_voice_user = models.ForeignKey(
        "connect.VoiceUser",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="calls_answered",
    )
    called_voice_users = models.ManyToManyField(
        "connect.VoiceUser",
        blank=True,
        related_name="calls_received",
    )
    voicemail_url = models.URLField(max_length=1024, blank=True, default="")
    voicemail_duration = models.PositiveIntegerField(default=0)
    transcript = models.TextField(blank=True, default="")
    summary = models.TextField(blank=True, default="")
    notes = models.TextField(blank=True, default="", help_text="Human notes; never overwritten by call analysis.")
    has_error = models.BooleanField(default=False)
    error_code = models.CharField(max_length=64, blank=True, default="")
    error_message = models.TextField(blank=True, default="")

    objects = CallManager()

    class Meta:
        """Django model options for the call ledger."""

        abstract = True
        ordering = ("-created_at", "sqid")
        rebac_resource_type = "connect/call"

    def __str__(self) -> str:
        """Return a readable call label for Django displays."""

        return f"{self.get_direction_display()} {self.caller} → {self.called}"

    @property
    def is_terminal(self) -> bool:
        """Return whether this call reached a terminal status."""

        return self.status in TERMINAL_CALL_STATUSES

    @property
    def duration_human(self) -> str:
        """Return the talk time as ``M:SS`` for displays."""

        minutes, seconds = divmod(int(self.duration or 0), 60)
        return f"{minutes}:{seconds:02d}"

    def log_call(self) -> None:
        """Log the finished call's story on its own chatter thread.

        Posted once, when every leg is terminal. A missed incoming call names
        the dialed users who opted into missed-call notifications, so the note
        doubles as their needs-attention marker.
        """

        note = (
            f"{self.get_status_display()} {self.get_direction_display().lower()} call"
            f" from {self.caller or 'unknown'} to {self.called or 'unknown'}"
            f" ({self.duration_human})"
        )
        answered = self.answered_voice_user
        if answered is not None:
            note += f", answered by {answered}"
        if self.direction == self.CallDirection.INCOMING and self.status != CallStatus.COMPLETED:
            missed = [str(profile) for profile in self.called_voice_users.filter(missed_calls_notify=True)]
            if missed:
                note += f" — missed by {', '.join(missed)}"
        self.message_log(note)

    def set_analysis(self, transcript: str, summary: str) -> None:
        """Store the durable call analysis synced up from a recording."""

        self.transcript = transcript
        self.summary = summary
        self.save(update_fields=["transcript", "summary", "updated_at"])

    def redial(self, voice_user: models.Model) -> models.Model:
        """Re-dial this call's external number through ``voice_user``'s provider."""

        number = self.caller if self.direction == self.CallDirection.INCOMING else self.called
        return voice_user.originate(number, partner=self.partner, whatsapp=self.medium == CallMedium.WHATSAPP)

    def request_analysis(self) -> int:
        """Queue recorded audio after the caller's call-write authorization."""
        with system_context(reason="connect.call.request_analysis"):
            recordings = list(self.recordings.exclude(media_url=""))
            for recording in recordings:
                recording.request_analysis()
        return len(recordings)


class FavoriteNumber(SqidMixin, AuditMixin, AngeeModel, concrete=True):
    """A personal named dialing shortcut; AuditMixin owns its creator."""

    sqid_prefix = "fav_"
    name = models.CharField(max_length=128)
    number = models.CharField(max_length=64)

    class Meta:
        abstract = True
        ordering = ("name", "sqid")
        rebac_resource_type = "connect/favoritenumber"
        constraints = [
            models.UniqueConstraint(fields=("created_by", "number"), name="connect_favorite_creator_number"),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        """Keep extensions dialable and normalize external numbers with parties."""
        super().clean()
        self.name = self.name.strip()
        number = self.number.strip()
        if not self.name:
            raise ValidationError({"name": "A name is required."})
        if not re.fullmatch(r"\+?[0-9 ()\-\.]+", number):
            raise ValidationError({"number": "Enter a phone number or extension."})
        handle = self._meta.apps.get_model("parties", "Handle")
        self.number = handle.normalize_value(handle.Platform.PHONE, number)
        if not self.number:
            raise ValidationError({"number": "Enter a phone number or extension."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Normalize shortcuts on ORM writes as well as on form validation."""
        self.clean()
        super().save(*args, **kwargs)


class CallLegQuerySet(AngeeQuerySet[Any]):
    """REBAC-scoped call-leg queryset."""


class CallLegManager(AngeeManager.from_queryset(CallLegQuerySet)):  # type: ignore[misc]
    """Owns the idempotent per-leg event upsert providers write through."""

    def record_event(self, account: models.Model | None, event: LegEvent) -> models.Model:
        """Create or update one leg from a neutral provider event.

        Idempotent on ``(account, external_id)``. Two update guards survive
        from the source platform because click-to-call legs know facts their
        own status webhooks cannot report: a transport-level ``sip:``/
        ``client:`` URI never replaces a real dialed destination, and
        ``medium`` never downgrades ``whatsapp → phone`` (the agent leg of a
        WhatsApp call rides plain voice by design).
        """

        if not event.external_id:
            raise ValidationError("A leg event requires the provider's external_id.")
        with system_context(reason="connect.callleg.record_event"), transaction.atomic():
            leg = self.filter(account=account, external_id=event.external_id).lock_if_supported().first()
            if leg is None:
                try:
                    with transaction.atomic():
                        return self._create_from_event(account, event)
                except IntegrityError:
                    # A concurrent webhook won the insert between the read and
                    # this create (Twilio fires initiated/ringing near
                    # simultaneously and retries aggressively); fall through to
                    # the update path against the winner's row.
                    leg = self.filter(account=account, external_id=event.external_id).lock_if_supported().first()
                    if leg is None:
                        raise
            return self._update_from_event(leg, event)

    def _create_from_event(self, account: models.Model | None, event: LegEvent) -> models.Model:
        """Create a leg, resolving endpoints, parent, and partner."""

        voice_user_model = self.model._meta.apps.get_model("connect", "VoiceUser")
        caller_number, caller_user = self.model.resolve_endpoint(event.caller)
        called_number, called_user = self.model.resolve_endpoint(event.called or event.to)
        if event.caller_voice_user_id is not None:
            caller_user = voice_user_model._base_manager.filter(pk=event.caller_voice_user_id).first()
        if event.called_voice_user_id is not None:
            called_user = voice_user_model._base_manager.filter(pk=event.called_voice_user_id).first()
        leg = self.model(
            account=account,
            external_id=event.external_id,
            parent_external_id=event.parent_external_id,
            parent_leg=self._parent_for(account, event.parent_external_id),
            caller=event.caller,
            called=event.called,
            to=event.to,
            technical_direction=event.technical_direction or CallLeg.TechnicalDirection.INBOUND,
            status=event.status or CallStatus.QUEUED,
            duration=event.duration or 0,
            medium=event.medium or CallMedium.PHONE,
            caller_voice_user=caller_user,
            called_voice_user=called_user,
            caller_number=caller_number,
            called_number=called_number,
        )
        leg.partner = self._resolve_partner(leg)
        leg.save()
        return leg

    def _update_from_event(self, leg: models.Model, event: LegEvent) -> models.Model:
        """Apply a later event to an existing leg, honoring the overwrite guards."""

        voice_user_model = self.model._meta.apps.get_model("connect", "VoiceUser")
        if event.caller_voice_user_id is not None and leg.caller_voice_user_id is None:
            # A webhook-first race can create the leg before the originator's
            # own event carries its resolved endpoints; the hints still apply.
            leg.caller_voice_user = voice_user_model._base_manager.filter(
                pk=event.caller_voice_user_id
            ).first()
        if event.called_voice_user_id is not None and leg.called_voice_user_id is None:
            leg.called_voice_user = voice_user_model._base_manager.filter(
                pk=event.called_voice_user_id
            ).first()
        if event.status:
            leg.status = event.status
        if event.duration is not None:
            leg.duration = event.duration
        if event.technical_direction:
            leg.technical_direction = event.technical_direction
        if event.to:
            leg.to = event.to
        if event.called:
            called_number, called_user = self.model.resolve_endpoint(event.called)
            if called_user is not None and leg.called_voice_user_id is None:
                # The URI still identifies which agent was dialed.
                leg.called_voice_user = called_user
            if not self.model.is_endpoint_uri(event.called) or not leg.called_number:
                # Guard: keep a real dialed destination when a status event
                # reports the transport URI of the agent's own endpoint instead
                # (the URI stays verbatim in ``to``); an update carrying a real
                # number still overwrites.
                leg.called = event.called
                leg.called_number = called_number
        if event.medium == CallMedium.WHATSAPP:
            # Guard: an upgrade to whatsapp applies; a downgrade never does.
            leg.medium = CallMedium.WHATSAPP
        if leg.parent_leg_id is None and event.parent_external_id:
            leg.parent_external_id = event.parent_external_id
            leg.parent_leg = self._parent_for(leg.account, event.parent_external_id)
        leg.save()
        return leg

    def _parent_for(self, account: models.Model | None, parent_external_id: str) -> models.Model | None:
        """Return the already-recorded parent leg, when the event names one."""

        if not parent_external_id:
            return None
        return self.filter(account=account, external_id=parent_external_id).first()

    def _resolve_partner(self, leg: models.Model) -> models.Model | None:
        """Resolve the external party's contact for a new leg.

        The external side is the caller on an inbound leg and the called
        number when an agent dials out; a leg between two agents has no
        external party. Number matching is owned by ``parties.Handle``'s
        normalization, so local formats and E.164 converge on one handle.
        """

        if leg.caller_voice_user_id is not None and leg.called_voice_user_id is not None:
            return None
        if leg.caller_voice_user_id is not None or leg.technical_direction != CallLeg.TechnicalDirection.INBOUND:
            number = leg.called_number
        else:
            number = leg.caller_number
        return self.model.partner_for_number(number, medium=leg.medium)


class CallLeg(SqidMixin, AuditMixin, AngeeModel, concrete=True):
    """One provider leg of a call — the raw transport-level record.

    ``external_id`` is the provider's own leg identifier, unique within the
    provider ``account`` (the ``integrate.Integration`` row the webhook
    belongs to). The leg keeps raw endpoint values verbatim and denormalizes
    the parsed numbers for search and partner matching.
    """

    sqid_prefix = "leg_"

    class TechnicalDirection(models.TextChoices):
        """How the provider transported this leg."""

        INBOUND = "inbound", "Inbound"
        OUTBOUND_API = "outbound_api", "Outbound API"
        OUTBOUND_DIAL = "outbound_dial", "Outbound Dial"

    class RecordingState(models.TextChoices):
        """Runtime softphone recording-control state."""

        OFF = "off", "Off"
        STARTING = "starting", "Starting"
        ON = "on", "On"
        STOPPING = "stopping", "Stopping"
        ERROR = "error", "Error"

    call = models.ForeignKey(
        "connect.Call",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="legs",
    )
    account = models.ForeignKey(
        "integrate.Integration",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    """The provider account this leg arrived through; kept on delete=None so
    call history outlives a disconnected account."""
    external_id = models.CharField(max_length=255, db_index=True)
    parent_external_id = models.CharField(max_length=255, blank=True, default="")
    parent_leg = models.ForeignKey(
        "connect.CallLeg",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="child_legs",
    )
    caller = models.CharField(max_length=255, blank=True, default="")
    called = models.CharField(max_length=255, blank=True, default="")
    to = models.CharField(max_length=255, blank=True, default="")
    technical_direction = StateField(choices_enum=TechnicalDirection, default=TechnicalDirection.INBOUND)
    status = StateField(choices_enum=CallStatus, default=CallStatus.QUEUED)
    duration = models.PositiveIntegerField(default=0)
    medium = StateField(choices_enum=CallMedium, default=CallMedium.PHONE)
    partner = models.ForeignKey(
        "parties.Party",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    caller_voice_user = models.ForeignKey(
        "connect.VoiceUser",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    called_voice_user = models.ForeignKey(
        "connect.VoiceUser",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    caller_number = models.CharField(max_length=64, blank=True, default="", db_index=True)
    called_number = models.CharField(max_length=64, blank=True, default="", db_index=True)
    recording_state = StateField(choices_enum=RecordingState, default=RecordingState.OFF)
    recording_control_ref = models.CharField(max_length=255, blank=True, default="")
    recording_control_error = models.CharField(max_length=512, blank=True, default="")

    objects = CallLegManager()

    class Meta:
        """Django model options for the call-leg ledger."""

        abstract = True
        ordering = ("-created_at", "sqid")
        rebac_resource_type = "connect/callleg"
        constraints = (
            models.UniqueConstraint(
                fields=("account", "external_id"),
                name="%(app_label)s_%(class)s_uniq_account_external_id",
            ),
        )

    def __str__(self) -> str:
        """Return a readable leg label for Django displays."""

        return f"{self.external_id} ({self.status})"

    @property
    def is_terminal(self) -> bool:
        """Return whether this leg reached a terminal status."""

        return self.status in TERMINAL_CALL_STATUSES

    @classmethod
    def is_endpoint_uri(cls, raw: str) -> bool:
        """Return whether ``raw`` is a transport endpoint URI, not a number."""

        value = (raw or "").strip()
        if value.startswith(_WHATSAPP_PREFIX):
            value = value[len(_WHATSAPP_PREFIX) :]
        return _URI_RE.match(value) is not None

    @classmethod
    def resolve_endpoint(cls, raw: str) -> tuple[str, models.Model | None]:
        """Parse one raw endpoint value into ``(number, voice_user)``.

        Handles plain numbers, ``whatsapp:`` prefixes, and ``sip:``/``client:``
        URIs (with or without the scheme). A URI resolves through the provider
        backends' ``user_for_uri`` seam first, then through the cross-provider
        extension plan; the returned number is the user's extension when one
        exists, else the URI's user part.
        """

        value = (raw or "").strip()
        if value.startswith(_WHATSAPP_PREFIX):
            value = value[len(_WHATSAPP_PREFIX) :]
        voice_user_model = cls._meta.apps.get_model("connect", "VoiceUser")
        match = _URI_RE.match(value)
        if match is None:
            return value, voice_user_model.objects.get_by_extension(value) if value else None
        userinfo = match.group("user")
        user = voice_user_model.objects.get_by_uri(value)
        if user is None and userinfo.isdigit():
            user = voice_user_model.objects.get_by_extension(userinfo)
        if user is not None:
            return user.extension_number() or userinfo, user
        return userinfo, None

    @classmethod
    def partner_for_number(cls, number: str, *, medium: str = CallMedium.PHONE) -> models.Model | None:
        """Return the contact reachable at ``number``, via the handle owner.

        ``parties.Handle`` owns phone normalization (locked ``phonenumbers``),
        so a caller ID delivered in a local format still matches a handle
        stored as E.164 and vice versa.
        """

        if not number:
            return None
        handle_model = cls._meta.apps.get_model("parties", "Handle")
        platform = (
            handle_model.Platform.WHATSAPP if medium == CallMedium.WHATSAPP else handle_model.Platform.PHONE
        )
        platforms = {platform, handle_model.Platform.PHONE, handle_model.Platform.WHATSAPP}
        normalized = {handle_model.normalize_value(candidate, number) for candidate in platforms}
        handle = (
            handle_model._base_manager.filter(
                platform__in=tuple(platforms),
                normalized_value__in=tuple(normalized),
                party__isnull=False,
            )
            .select_related("party")
            .first()
        )
        return handle.party if handle is not None else None


class RecordingQuerySet(AngeeQuerySet[Any]):
    """REBAC-scoped recording queryset."""

    def transcription_pending(self) -> RecordingQuerySet:
        """Return recordings queued for the transcription task."""

        return self.filter(transcription_pending=True)


class RecordingManager(AngeeManager.from_queryset(RecordingQuerySet)):  # type: ignore[misc]
    """Owns recording registration from provider webhooks."""

    def register(self, **values: Any) -> models.Model:
        """Create one recording row, queueing analysis when configured.

        Transcription never runs in the webhook request: the row is flagged
        ``transcription_pending`` and drained by the ``connect.transcribe_recordings``
        beat task, so a slow inference call cannot time the provider out into
        retries and duplicates. The flag stays off while the deployment's
        ``CONNECT_TRANSCRIPTION_BACKEND`` is the ``none`` null object.
        """

        policy = self.model._meta.apps.get_model("connect", "ConnectSettings").current()
        pending = (
            str(getattr(settings, "CONNECT_TRANSCRIPTION_BACKEND", "none")) != "none"
            and (policy.enable_transcription or policy.enable_summary)
        )
        with system_context(reason="connect.recording.register"), transaction.atomic():
            source = str(values.get("source", "") or "")
            external_id = str(values.get("external_id", "") or "")
            if external_id:
                # Provider webhooks retry; a repeated callback must never mint
                # a second row (and a second paid transcription).
                existing = (
                    self.filter(source=source, external_id=external_id).lock_if_supported().first()
                )
                if existing is not None:
                    updatable = {"media_url", "duration", "status", "started_at", "call", "leg"}
                    changed = []
                    for field_name, value in values.items():
                        if field_name in updatable and value and getattr(existing, field_name) != value:
                            setattr(existing, field_name, value)
                            changed.append(field_name)
                    if changed:
                        existing.save(update_fields=[*changed, "updated_at"])
                    return existing
            recording = self.model(transcription_pending=pending, **values)
            recording.save()
            if pending:
                recording.dispatch_analysis()
        return recording


class Recording(SqidMixin, AuditMixin, AngeeModel, concrete=True):
    """Call audio plus its analysis.

    Audio is referenced by provider URL (fetched through the authenticated
    media proxy) or stored as a ``storage.File`` when the provider's downloads
    need API credentials. Analysis is synced up to the call so it survives
    recording deletion.
    """

    sqid_prefix = "rec_"

    call = models.ForeignKey(
        "connect.Call",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recordings",
    )
    leg = models.ForeignKey(
        "connect.CallLeg",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recordings",
    )
    external_id = models.CharField(max_length=255, blank=True, default="", db_index=True)
    media_url = models.URLField(max_length=1024, blank=True, default="")
    file = models.ForeignKey(
        "storage.File",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    duration = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=64, blank=True, default="")
    """Provider-reported processing status — deliberately vendor-opaque: unlike
    call statuses, nothing here branches on it."""
    source = models.CharField(max_length=64, blank=True, default="")
    """The provider key that registered this recording (scopes ``external_id``)."""
    transcript = models.TextField(blank=True, default="")
    summary = models.TextField(blank=True, default="")
    transcription_pending = models.BooleanField(default=False)
    summary_pending = models.BooleanField(default=False)
    """An explicit summary request, independent of the automatic switches."""
    transcription_error = models.CharField(max_length=512, blank=True, default="")

    objects = RecordingManager()

    class Meta:
        """Django model options for the recording ledger."""

        abstract = True
        ordering = ("-created_at", "sqid")
        rebac_resource_type = "connect/recording"
        constraints = (
            # One row per provider recording; blank ids (manually attached
            # audio) stay unconstrained.
            models.UniqueConstraint(
                fields=("source", "external_id"),
                condition=~models.Q(external_id=""),
                name="%(app_label)s_%(class)s_uniq_source_external_id",
            ),
        )

    def __str__(self) -> str:
        """Return a readable recording label for Django displays."""

        return self.external_id or self.sqid

    @property
    def audio_url(self) -> str:
        """Session-authorized playback URL; provider credentials stay server-side."""
        from django.urls import reverse

        return reverse("connect_recording_audio", kwargs={"sqid": self.sqid}) if self.media_url else ""

    def dispatch_analysis(self) -> None:
        """Wake the worker after commit; periodic draining recovers broker outages."""
        from connect.base.tasks import transcribe_recordings

        transaction.on_commit(lambda: transcribe_recordings.delay(), robust=True)

    def request_analysis(self) -> None:
        """Queue a manual summary, retaining any previously paid transcript."""
        if str(getattr(settings, "CONNECT_TRANSCRIPTION_BACKEND", "none")) == "none":
            raise ValidationError("Call analysis is not configured. Enable a transcription backend in the stack settings.")
        if not self.media_url and not self.transcript:
            raise ValidationError("This recording has no audio or transcript to summarize.")
        with system_context(reason="connect.recording.request_analysis"), transaction.atomic():
            self.transcription_pending = True
            self.summary_pending = True
            self.transcription_error = ""
            self.save(update_fields=["transcription_pending", "summary_pending", "transcription_error", "updated_at"])
            self.dispatch_analysis()

    def download_audio(self, *, cap: int = 50 * 1024 * 1024) -> bytes:
        """Fetch bounded audio through integrate's pinned HTTP client and provider auth."""

        if not self.media_url:
            raise ValidationError("This recording has no audio URL.")
        headers: dict[str, str] = {}
        account = self.leg.account if self.leg is not None else None
        voice_user = self._meta.apps.get_model("connect", "VoiceUser")
        for backend in voice_user.telephony_backend_classes():
            auth = backend.media_auth(self.media_url, account=account)
            if auth is not None:
                token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode("ascii")
                headers["Authorization"] = f"Basic {token}"
                break
        content = HttpClient().download_capped(
            self.media_url, cap=cap, headers=headers or None, follow_redirects=True,
        )
        if content is None:
            raise ValidationError("Recording download failed or exceeded the audio size limit.")
        return content

    def set_analysis(self, transcript: str, summary: str, *, error: str = "") -> None:
        """Store analysis, clear the queue flag, and sync the call's durable copy.

        Single-attempt semantics: success and failure both clear
        ``transcription_pending`` so the queue never re-sends the same audio.
        """

        self.transcript = transcript
        self.summary = summary
        self.transcription_error = error
        self.transcription_pending = False
        self.summary_pending = False
        self.save(
            update_fields=[
                "transcript",
                "summary",
                "transcription_error",
                "transcription_pending",
                "summary_pending",
                "updated_at",
            ]
        )
        if self.call_id is not None and (transcript or summary):
            self.call.set_analysis(transcript, summary)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        """Delete the recording, preserving its analysis on the linked call."""

        if self.call_id is not None and (self.transcript or self.summary):
            self.call.set_analysis(self.transcript, self.summary)
        return super().delete(*args, **kwargs)

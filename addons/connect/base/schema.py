"""GraphQL schema contributions for the Connect base addon.

The transport facts are read-only: calls, legs, and recordings are
written exclusively by the provider webhook verbs, so there is no raw insert
that could bypass assembly. Only human call notes accept raw updates. Voice users are managed rows (REBAC gates create
on the const admin). The write path callers get is the authored verbs —
``originateCall`` and ``redial`` — which dispatch to the user's selected
telephony backend. Live console updates ride the standard ``changes`` feeds.
"""

from __future__ import annotations

from typing import Any, cast

import strawberry
import strawberry_django
from angee.graphql.actions import (
    ActionResult,
    action_guard,
    authorized_action_target,
    session_user,
)
from angee.graphql.data.hasura import hasura_model_resource
from angee.graphql.node import AngeeNode
from angee.graphql.relations import actor_scoped_to_one
from angee.graphql.subscriptions import changes
from angee.iam.schema import UserType
from angee.integrate.errors import IntegrationError
from angee.parties.schema import PartyType
from django.apps import apps
from strawberry import auto

Call = apps.get_model("connect", "Call")
CallLeg = apps.get_model("connect", "CallLeg")
Recording = apps.get_model("connect", "Recording")
VoiceUser = apps.get_model("connect", "VoiceUser")
FavoriteNumber = apps.get_model("connect", "FavoriteNumber")
ConnectSettings = apps.get_model("connect", "ConnectSettings")


@strawberry_django.type(ConnectSettings)
class ConnectSettingsType(AngeeNode):
    """Administrator-managed automatic analysis preferences."""

    enable_transcription: auto
    enable_summary: auto
    summary_prompt: auto


@strawberry.type
class ConnectSettingsQuery:
    @strawberry.field
    def current_connect_settings(self, info: strawberry.Info) -> ConnectSettingsType | None:
        user = session_user(info)
        policy = ConnectSettings.current()
        return ConnectSettings.objects.with_actor(user).filter(pk=policy.pk).first()


@strawberry_django.type(FavoriteNumber)
class FavoriteNumberType(AngeeNode):
    """A personal named phone shortcut."""

    name: auto
    number: auto
    created_at: auto
    updated_at: auto


@strawberry_django.type(VoiceUser)
class VoiceUserType(AngeeNode):
    """One agent's voice profile."""

    record_calls: auto
    voicemail_enabled: auto
    voicemail_prompt: auto
    missed_calls_notify: auto
    greeting_message: auto
    language: auto
    voice: auto
    active: auto
    originate_backend: auto
    created_at: auto
    updated_at: auto

    user: UserType | None = actor_scoped_to_one("user")


@strawberry_django.type(Call)
class CallType(AngeeNode):
    """One assembled call in the ledger."""

    caller: auto
    called: auto
    direction: auto
    medium: auto
    status: auto
    duration: auto
    voicemail_url: auto
    voicemail_duration: auto
    transcript: auto
    summary: auto
    notes: auto
    has_error: auto
    error_code: auto
    error_message: auto
    created_at: auto
    updated_at: auto

    partner: PartyType | None = actor_scoped_to_one("partner")
    caller_voice_user: VoiceUserType | None = actor_scoped_to_one("caller_voice_user")
    answered_voice_user: VoiceUserType | None = actor_scoped_to_one("answered_voice_user")

    @strawberry_django.field(only=["duration"])
    def duration_human(self) -> str:
        """Return the talk time as ``M:SS``."""

        return cast(Any, self).duration_human


@strawberry_django.type(CallLeg)
class CallLegType(AngeeNode):
    """One provider transport leg of a call."""

    external_id: auto
    parent_external_id: auto
    caller: auto
    called: auto
    to: auto
    technical_direction: auto
    status: auto
    duration: auto
    medium: auto
    caller_number: auto
    called_number: auto
    recording_state: auto
    created_at: auto
    updated_at: auto

    call: CallType | None = actor_scoped_to_one("call")


@strawberry_django.type(Recording)
class RecordingType(AngeeNode):
    """One call recording and its analysis."""

    external_id: auto
    media_url: auto
    duration: auto
    started_at: auto
    status: auto
    source: auto
    transcript: auto
    summary: auto
    transcription_pending: auto
    transcription_error: auto
    created_at: auto
    updated_at: auto

    call: CallType | None = actor_scoped_to_one("call")

    @strawberry_django.field(only=["media_url", "sqid"])
    def audio_url(self) -> str:
        return cast(Any, self).audio_url


_CALL_RESOURCE = hasura_model_resource(
    CallType,
    model=Call,
    name="calls",
    filterable=["id", "direction", "medium", "status", "caller", "called", "has_error", "created_at"],
    sortable=["created_at", "updated_at", "duration", "status"],
    aggregatable=["id", "duration"],
    groupable=["direction", "medium", "status"],
    insert=False,
    updatable=["notes"],
    delete=False,
    id_column="sqid",
)

_CALL_LEG_RESOURCE = hasura_model_resource(
    CallLegType,
    model=CallLeg,
    name="call_legs",
    filterable=["id", "external_id", "status", "technical_direction", "created_at"],
    sortable=["created_at", "duration"],
    aggregatable=["id"],
    insert=False,
    update=False,
    delete=False,
    id_column="sqid",
)

_RECORDING_RESOURCE = hasura_model_resource(
    RecordingType,
    model=Recording,
    name="connect_recordings",
    filterable=["id", "external_id", "status", "transcription_pending", "created_at"],
    sortable=["created_at", "duration"],
    aggregatable=["id"],
    insert=False,
    update=False,
    delete=False,
    id_column="sqid",
)

_VOICE_USER_RESOURCE = hasura_model_resource(
    VoiceUserType,
    model=VoiceUser,
    name="voice_users",
    filterable=["id", "active", "originate_backend"],
    sortable=["created_at"],
    aggregatable=["id"],
    id_column="sqid",
)


@strawberry.type
class ConnectActionMutation:
    """Authored telephony verbs dispatching to the user's selected provider."""

    @strawberry.mutation
    @action_guard("Could not queue the recording summary.")
    def make_summary(self, info: strawberry.Info, id: strawberry.ID) -> ActionResult:
        """Queue a summary for an authorized recording participant or admin."""
        recording = authorized_action_target(info, Recording, id, "summarize")
        recording.request_analysis()
        return ActionResult(ok=True, message="Summary queued.")

    @strawberry.mutation
    @action_guard("Could not queue call analysis.")
    def analyze_call(self, info: strawberry.Info, id: strawberry.ID) -> ActionResult:
        """Explicitly queue/retry analysis for a participant's recorded call."""
        call = authorized_action_target(info, Call, id, "write")
        count = call.request_analysis()
        return ActionResult(
            ok=bool(count),
            message="Analysis queued." if count else "No recording is available yet.",
        )

    @strawberry.mutation
    @action_guard("Could not place the call.", errors=(IntegrationError,))
    def originate_call(self, info: strawberry.Info, number: str, whatsapp: bool = False) -> ActionResult:
        """Click-to-call ``number`` as the session user's voice profile.

        The voice user is always the caller's own (resolved by the session,
        never an input), so the verb cannot originate on someone else's line.
        """

        user = session_user(info)
        voice_user = VoiceUser.objects.filter(user=user).first()
        if voice_user is None:
            return ActionResult(ok=False, message="You have no voice profile.")
        voice_user.originate(number, whatsapp=whatsapp)
        return ActionResult(ok=True, message="Calling…")

    @strawberry.mutation
    @action_guard("Could not redial the call.", errors=(IntegrationError,))
    def redial(self, info: strawberry.Info, id: strawberry.ID) -> ActionResult:
        """Re-dial a call's external number after the row-scoped write preflight."""

        call = authorized_action_target(info, Call, id, "write")
        user = session_user(info)
        voice_user = VoiceUser.objects.filter(user=user).first()
        if voice_user is None:
            return ActionResult(ok=False, message="You have no voice profile.")
        call.redial(voice_user)
        return ActionResult(ok=True, message="Calling…")


_FAVORITE_RESOURCE = hasura_model_resource(
    FavoriteNumberType,
    model=FavoriteNumber,
    name="favorite_numbers",
    filterable=["id", "name", "number"],
    sortable=["name", "created_at"],
    aggregatable=["id"],
    writable=["name", "number"],
    id_column="sqid",
)

_SETTINGS_RESOURCE = hasura_model_resource(
    ConnectSettingsType,
    model=ConnectSettings,
    name="connect_settings",
    filterable=["id"],
    sortable=["id"],
    aggregatable=["id"],
    insert=False,
    updatable=["enable_transcription", "enable_summary", "summary_prompt"],
    delete=False,
    id_column="sqid",
)

_RESOURCES = (_CALL_RESOURCE, _CALL_LEG_RESOURCE, _RECORDING_RESOURCE, _VOICE_USER_RESOURCE, _FAVORITE_RESOURCE, _SETTINGS_RESOURCE)

_NODES = (CallType, CallLegType, RecordingType, VoiceUserType, FavoriteNumberType, ConnectSettingsType)


schemas = {
    "console": {
        "query": [*[resource.query for resource in _RESOURCES], ConnectSettingsQuery],
        "mutation": [
            *[resource.mutation for resource in _RESOURCES],
            ConnectActionMutation,
        ],
        "subscription": [
            changes(Call, field="callChanged"),
            changes(CallLeg, field="callLegChanged"),
            changes(Recording, field="recordingChanged"),
        ],
        "types": [
            *_NODES,
            *[type_ for resource in _RESOURCES for type_ in resource.types],
        ],
    },
}

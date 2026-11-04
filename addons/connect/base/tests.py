"""Tests for the Connect base addon — the provider-agnostic call ledger.

Django TestCase tests run through the consuming stack's native pytest fixtures.
Ledger writes run through the two
manager verbs providers use (``record_event`` / ``record_leg_event``), which
elevate internally — the tests exercise them exactly as a provider webhook
does. The isolation test syncs the REBAC schema and reads through actor-scoped
querysets, the row scope the GraphQL resources apply.
"""

from __future__ import annotations

from typing import Any

from connect.base.backends import LegEvent
from connect.base.models import CallMedium, CallStatus
from django.apps import apps
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.test import TestCase
from rebac import system_context


def _model(name: str) -> Any:
    """Return one composed connect runtime model by name."""

    return apps.get_model("connect", name)


def _user(username: str) -> Any:
    """Create a real ``iam.User`` — a REBAC subject for the isolation tests."""

    with system_context(reason="connect tests setup"):
        return apps.get_model("iam", "User").objects.create(username=username, email=f"{username}@x.test")


def _voice_user(username: str, **fields: Any) -> Any:
    """Create a voice profile for a fresh user."""

    with system_context(reason="connect tests setup"):
        return _model("VoiceUser").objects.create(user=_user(username), **fields)


def _party_with_phone(number: str, *, name: str = "Caller Co") -> Any:
    """Create a party reachable at ``number`` through the parties handle owner."""

    handle_model = apps.get_model("parties", "Handle")
    with system_context(reason="connect tests setup"):
        party = apps.get_model("parties", "Party").objects.create(display_name=name)
        handle_model.objects.create(platform=handle_model.Platform.PHONE, value=number, party=party)
    return party


class CallLegEventTests(TestCase):
    """The idempotent per-leg upsert and its overwrite guards."""

    def test_create_parses_numbers_and_resolves_partner(self) -> None:
        """A first event creates the leg with parsed numbers and the matched contact."""

        party = _party_with_phone("+15551234567")
        leg = _model("CallLeg").objects.record_event(
            None,
            LegEvent(
                external_id="L1",
                caller="whatsapp:+15551234567",
                called="+15550001111",
                technical_direction="inbound",
                status=CallStatus.RINGING,
                medium=CallMedium.WHATSAPP,
            ),
        )
        self.assertEqual(leg.caller_number, "+15551234567")
        self.assertEqual(leg.called_number, "+15550001111")
        self.assertEqual(leg.medium, CallMedium.WHATSAPP)
        self.assertEqual(leg.partner_id, party.pk)

    def test_partner_matches_local_format_against_e164_handle(self) -> None:
        """A caller ID in local punctuation still matches the E.164 handle."""

        party = _party_with_phone("+14155552671")
        leg = _model("CallLeg").objects.record_event(
            None,
            LegEvent(external_id="L2", caller="+1 (415) 555-2671", technical_direction="inbound"),
        )
        self.assertEqual(leg.partner_id, party.pk)

    def test_update_is_idempotent_and_guards_survive(self) -> None:
        """A later event updates in place; transport URIs and medium never regress."""

        legs = _model("CallLeg").objects
        leg = legs.record_event(
            None,
            LegEvent(
                external_id="L3",
                caller="+15551230000",
                called="+15559990000",
                technical_direction="outbound_api",
                status=CallStatus.RINGING,
                medium=CallMedium.WHATSAPP,
            ),
        )
        updated = legs.record_event(
            None,
            LegEvent(
                external_id="L3",
                called="client:agent@example.sip.test",
                status=CallStatus.COMPLETED,
                duration=42,
                medium=CallMedium.PHONE,
            ),
        )
        self.assertEqual(updated.pk, leg.pk)
        with system_context(reason="connect tests read"):
            count = legs.filter(external_id="L3").count()
        self.assertEqual(count, 1)
        self.assertEqual(updated.status, CallStatus.COMPLETED)
        self.assertEqual(updated.duration, 42)
        # Guard 1: the real dialed destination survives the transport URI echo.
        self.assertEqual(updated.called_number, "+15559990000")
        # Guard 2: medium never downgrades whatsapp → phone.
        self.assertEqual(updated.medium, CallMedium.WHATSAPP)

    def test_extension_caller_resolves_voice_user(self) -> None:
        """A ``client:`` URI caller resolves to no user without a provider, but keeps the user part."""

        leg = _model("CallLeg").objects.record_event(
            None,
            LegEvent(external_id="L4", caller="client:alice@example.sip.test", technical_direction="inbound"),
        )
        self.assertEqual(leg.caller_number, "alice")
        self.assertIsNone(leg.caller_voice_user_id)

    def test_domainless_client_is_an_endpoint_uri(self) -> None:
        """Client identities without a SIP domain still use the provider resolver."""

        model = _model("CallLeg")
        self.assertTrue(model.is_endpoint_uri("client:browseronly"))
        self.assertEqual(model.resolve_endpoint("client:unknown-client"), ("unknown-client", None))
        self.assertFalse(model.is_endpoint_uri("+15551234567"))


class CallAssemblyTests(TestCase):
    """The call state machine assembled from leg events."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        # Assembly writes real `participant` tuples; the local REBAC backend
        # validates them against the persisted schema.
        call_command("rebac", "sync", verbosity=0)

    def _record(self, event: LegEvent, error_data: dict[str, Any] | None = None) -> tuple[Any, Any]:
        leg = _model("CallLeg").objects.record_event(None, event)
        call = _model("Call").objects.record_leg_event(leg, error_data=error_data)
        return leg, call

    def test_first_leg_creates_call_with_direction(self) -> None:
        """An inbound first leg creates an incoming call carrying its endpoints."""

        _leg, call = self._record(
            LegEvent(
                external_id="A1",
                caller="+15551234567",
                called="+15550001111",
                technical_direction="inbound",
                status=CallStatus.RINGING,
            )
        )
        self.assertEqual(call.direction, call.CallDirection.INCOMING)
        self.assertEqual(call.caller, "+15551234567")
        self.assertEqual(call.status, CallStatus.RINGING)

    def test_late_originator_hint_corrects_incoming_direction(self) -> None:
        """A webhook-first call becomes outgoing once its originating user is known."""

        agent = _voice_user("late-originator")
        _leg, call = self._record(LegEvent(external_id="late-parent", technical_direction="inbound"))
        self.assertEqual(call.direction, call.CallDirection.INCOMING)
        _leg, call = self._record(LegEvent(external_id="late-parent", caller_voice_user_id=agent.pk))
        self.assertEqual(call.direction, call.CallDirection.OUTGOING)
        self.assertEqual(call.caller_voice_user_id, agent.pk)

    def test_outbound_api_direction_and_called_fixup(self) -> None:
        """A click-to-call parent takes its destination from the child leg."""

        agent = _voice_user("agent-fixup")
        _parent, call = self._record(
            LegEvent(
                external_id="A2",
                caller="+15550001111",
                called="client:agent@example.sip.test",
                technical_direction="outbound_api",
                status=CallStatus.IN_PROGRESS,
                caller_voice_user_id=agent.pk,
            )
        )
        self.assertEqual(call.direction, call.CallDirection.OUTGOING)
        _child, call = self._record(
            LegEvent(
                external_id="A2-child",
                parent_external_id="A2",
                caller="+15550001111",
                called="+15559990000",
                technical_direction="outbound_dial",
                status=CallStatus.IN_PROGRESS,
            )
        )
        self.assertEqual(call.called, "+15559990000")
        with system_context(reason="connect tests read"):
            leg_count = call.legs.count()
        self.assertEqual(leg_count, 2)

    def test_status_follows_newest_leg_duration_first(self) -> None:
        """Status tracks the newest leg while duration stays with the first."""

        _leg, call = self._record(
            LegEvent(
                external_id="A3",
                caller="+15551",
                technical_direction="inbound",
                status=CallStatus.IN_PROGRESS,
                duration=120,
            )
        )
        _child, call = self._record(
            LegEvent(
                external_id="A3-b",
                parent_external_id="A3",
                caller="+15551",
                technical_direction="outbound_dial",
                status=CallStatus.COMPLETED,
                duration=90,
            )
        )
        self.assertEqual(call.status, CallStatus.COMPLETED)
        self.assertEqual(call.duration, 120)

    def test_terminal_call_logs_once_and_stamps_answered(self) -> None:
        """Completion stamps the answering user and logs one chatter note."""

        agent = _voice_user("agent-answering")
        leg, call = self._record(
            LegEvent(
                external_id="A4",
                caller="+15551234567",
                called="100",
                technical_direction="inbound",
                status=CallStatus.IN_PROGRESS,
                called_voice_user_id=agent.pk,
            )
        )
        leg, call = self._record(
            LegEvent(external_id="A4", status=CallStatus.COMPLETED, duration=33)
        )
        self.assertEqual(call.answered_voice_user_id, agent.pk)
        with system_context(reason="connect tests read"):
            thread = call.message_thread(create=False)
            self.assertIsNotNone(thread)
            bodies = [str(message.preview) for message in thread.messages.all()]
        self.assertTrue(any("Completed incoming call" in body for body in bodies), bodies)
        # A repeated terminal event must not log a second note.
        leg, call = self._record(LegEvent(external_id="A4", status=CallStatus.COMPLETED, duration=33))
        with system_context(reason="connect tests read"):
            count = call.message_thread(create=False).messages.count()
        self.assertEqual(count, 1)

    def test_error_data_lands_on_the_call(self) -> None:
        """Provider error data is recorded verbatim on the call."""

        _leg, call = self._record(
            LegEvent(external_id="A5", caller="+15551", technical_direction="inbound", status=CallStatus.FAILED),
            error_data={"code": "32009", "message": "carrier rejected"},
        )
        self.assertTrue(call.has_error)
        self.assertEqual(call.error_code, "32009")
        self.assertEqual(call.error_message, "carrier rejected")


class DispatchTests(TestCase):
    """Provider dispatch on the voice profile."""

    def test_originate_without_provider_is_refused(self) -> None:
        """The null backend refuses with the operator-actionable reason."""

        agent = _voice_user("agent-none")
        with system_context(reason="connect tests"), self.assertRaises(ValidationError):
            agent.originate("+15550001111")

    def test_originate_requires_a_number(self) -> None:
        """An empty destination fails before any backend dispatch."""

        agent = _voice_user("agent-nonumber")
        with system_context(reason="connect tests"), self.assertRaises(ValidationError):
            agent.originate("")


class LedgerIsolationTests(TestCase):
    """Participant-scoped visibility — the ledger's REBAC contract."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        call_command("rebac", "sync", verbosity=0)

    def test_participant_reads_own_call_outsider_does_not(self) -> None:
        """A dialed agent reads the call; an unrelated user reads nothing."""

        agent = _voice_user("agent-participant")
        outsider = _user("outsider")
        leg = _model("CallLeg").objects.record_event(
            None,
            LegEvent(
                external_id="I1",
                caller="+15551234567",
                technical_direction="inbound",
                status=CallStatus.COMPLETED,
                called_voice_user_id=agent.pk,
            ),
        )
        call = _model("Call").objects.record_leg_event(leg)
        call_model = _model("Call")
        agent_sees = list(call_model.objects.with_actor(agent.user).filter(pk=call.pk))
        outsider_sees = list(call_model.objects.with_actor(outsider).filter(pk=call.pk))
        self.assertEqual([row.pk for row in agent_sees], [call.pk])
        self.assertEqual(outsider_sees, [])

    def test_leg_visibility_derives_from_the_call(self) -> None:
        """Legs are readable exactly where their call is."""

        agent = _voice_user("agent-legread")
        outsider = _user("outsider-legread")
        leg = _model("CallLeg").objects.record_event(
            None,
            LegEvent(
                external_id="I2",
                caller="+15550002222",
                technical_direction="inbound",
                status=CallStatus.COMPLETED,
                called_voice_user_id=agent.pk,
            ),
        )
        _model("Call").objects.record_leg_event(leg)
        leg_model = _model("CallLeg")
        self.assertEqual([row.pk for row in leg_model.objects.with_actor(agent.user).filter(pk=leg.pk)], [leg.pk])
        self.assertEqual(list(leg_model.objects.with_actor(outsider).filter(pk=leg.pk)), [])


class RecordingMediaProxyTests(TestCase):
    """The authenticated recording audio proxy."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        call_command("rebac", "sync", verbosity=0)

    def _recording_for(self, agent: Any) -> Any:
        leg = _model("CallLeg").objects.record_event(
            None,
            LegEvent(
                external_id=f"M-{agent.pk}",
                caller="+15551230000",
                technical_direction="inbound",
                status=CallStatus.COMPLETED,
                called_voice_user_id=agent.pk,
            ),
        )
        call = _model("Call").objects.record_leg_event(leg)
        return _model("Recording").objects.register(
            call=call, leg=leg, external_id=f"RE-{agent.pk}", media_url="https://media.example.test/a.wav"
        )

    def test_participant_streams_audio_outsider_gets_404(self) -> None:
        """The proxy authorizes through the call's participant scope."""

        from unittest import mock

        agent = _voice_user("agent-media")
        outsider = _user("outsider-media")
        recording = self._recording_for(agent)
        with mock.patch("connect.base.models.HttpClient") as client_class:
            client_class.return_value.download_capped.return_value = b"RIFFaudio"
            with system_context(reason="connect tests login"):
                # force_login's last_login save is a REBAC-guarded write.
                self.client.force_login(agent.user, backend="angee.iam.auth.ModelBackend")
            allowed = self.client.get(f"/connect/recordings/{recording.sqid}/audio")
            with system_context(reason="connect tests login"):
                self.client.force_login(outsider, backend="angee.iam.auth.ModelBackend")
            denied = self.client.get(f"/connect/recordings/{recording.sqid}/audio")
        self.assertEqual(allowed.status_code, 200)
        self.assertEqual(allowed.content, b"RIFFaudio")
        self.assertEqual(denied.status_code, 404)


class PhoneWorkspaceTests(TestCase):
    """Human notes and personal shortcuts retain their own access and lifecycle."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        call_command("rebac", "sync", verbosity=0)

    def test_favorites_are_private_and_normalized(self) -> None:
        from rebac import actor_context

        owner, outsider = _user("favorite-owner"), _user("favorite-outsider")
        with actor_context(owner):
            favorite = _model("FavoriteNumber").objects.create(name="Office", number="+1 (415) 555-2671")
        self.assertEqual(favorite.created_by_id, owner.pk)
        self.assertEqual(favorite.number, "+14155552671")
        self.assertTrue(_model("FavoriteNumber").objects.with_actor(owner).filter(pk=favorite.pk).exists())
        self.assertFalse(_model("FavoriteNumber").objects.with_actor(outsider).filter(pk=favorite.pk).exists())
        with actor_context(outsider), self.assertRaises(PermissionDenied):
            favorite.name = "Stolen"
            favorite.with_actor(outsider).save()

    def test_analysis_and_webhooks_preserve_human_notes(self) -> None:
        leg = _model("CallLeg").objects.record_event(None, LegEvent(external_id="notes-leg", status="ringing"))
        call = _model("Call").objects.record_leg_event(leg)
        with system_context(reason="notes test"):
            call.notes = "Send the agreed quote tomorrow."
            call.save(update_fields=["notes"])
            call.set_analysis("Transcript", "Summary")
        leg = _model("CallLeg").objects.record_event(None, LegEvent(external_id="notes-leg", status="completed"))
        call = _model("Call").objects.record_leg_event(leg)
        self.assertEqual(call.notes, "Send the agreed quote tomorrow.")

    def test_disabled_analysis_keeps_pending_recordings(self) -> None:
        from unittest.mock import patch
        from django.test import override_settings
        from connect.base.tasks import transcribe_recordings

        with override_settings(CONNECT_TRANSCRIPTION_BACKEND="none"), patch("connect.base.tasks.task_lock") as lock:
            self.assertEqual(transcribe_recordings(), 0)
            lock.assert_not_called()


class RecordingAnalysisTests(TestCase):
    """Automatic policy, durable manual requests and transaction-safe dispatch."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        call_command("rebac", "sync", verbosity=0)

    def test_settings_are_shared_and_not_writable_by_an_agent(self) -> None:
        policy = _model("ConnectSettings").current()
        self.assertEqual(policy.pk, _model("ConnectSettings").current().pk)
        self.assertEqual(policy.summary_prompt, "Summarize the call in speaker's language")
        user = _user("settings-outsider")
        self.assertFalse(_model("ConnectSettings").objects.with_actor(user).exists())
        with self.assertRaises(PermissionDenied):
            policy.enable_summary = False
            policy.with_actor(user).save()

    def test_automatic_switches_and_callback_deduplication(self) -> None:
        from django.test import override_settings
        from unittest.mock import patch

        policy = _model("ConnectSettings").current()
        with system_context(reason="test automatic policy"):
            policy.enable_transcription = policy.enable_summary = False
            policy.save()
        with override_settings(CONNECT_TRANSCRIPTION_BACKEND="agents_openai"), patch("connect.base.tasks.transcribe_recordings.delay") as dispatch:
            with self.captureOnCommitCallbacks(execute=True):
                skipped = _model("Recording").objects.register(external_id="disabled", media_url="https://example.com/audio.wav")
            self.assertFalse(skipped.transcription_pending)
            dispatch.assert_not_called()
            with system_context(reason="enable transcription"):
                policy.enable_transcription = True
                policy.save()
            with self.captureOnCommitCallbacks(execute=True):
                recording = _model("Recording").objects.register(external_id="enabled", media_url="https://example.com/audio.wav")
                duplicate = _model("Recording").objects.register(external_id="enabled", media_url="https://example.com/audio.wav")
                dispatch.assert_not_called()
            self.assertEqual(recording.pk, duplicate.pk)
            self.assertTrue(recording.transcription_pending)
            dispatch.assert_called_once()

    def test_manual_summary_queues_with_automatic_processing_disabled(self) -> None:
        from django.test import override_settings
        from unittest.mock import patch

        with system_context(reason="manual analysis test"):
            recording = _model("Recording").objects.create(transcript="Already transcribed.")
        with override_settings(CONNECT_TRANSCRIPTION_BACKEND="agents_openai"), patch("connect.base.tasks.transcribe_recordings.delay") as dispatch:
            with self.captureOnCommitCallbacks(execute=True):
                recording.request_analysis()
                dispatch.assert_not_called()
            self.assertTrue(recording.transcription_pending)
            self.assertTrue(recording.summary_pending)
            self.assertEqual(recording.transcript, "Already transcribed.")
            dispatch.assert_called_once()
        with system_context(reason="settle manual analysis"):
            recording.set_analysis(recording.transcript, "Done")
        self.assertFalse(recording.summary_pending)
        self.assertFalse(recording.transcription_pending)

    def test_queue_rejects_unconfigured_backend(self) -> None:
        from django.test import override_settings
        recording = _model("Recording")(transcript="Speech")
        with override_settings(CONNECT_TRANSCRIPTION_BACKEND="none"), self.assertRaisesMessage(ValidationError, "not configured"):
            recording.request_analysis()

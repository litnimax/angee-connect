"""Tests for the Connect base addon — the provider-agnostic call ledger.

Django-native (``manage.py test connect``). Ledger writes run through the two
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
from django.core.exceptions import ValidationError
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
        fake_response = mock.Mock(status_code=200, content=b"RIFFaudio", headers={"content-type": "audio/wav"})
        with mock.patch("connect.base.views.HttpClient") as client_class:
            client_class.return_value.get.return_value = fake_response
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

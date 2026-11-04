"""Tests for the Twilio provider addon.

Django TestCase tests run through the consuming stack's native pytest fixtures.
The vendor API is
substituted through the backend's declared ``client_class`` test seam — no
network. Webhook flows drive the real URL surface with the Django test client;
signature validation is exercised both ways.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest import mock

from connect.twilio.backend import TwilioAccountBackend, TwilioMessagingBackend, TwilioTelephonyBackend
from connect.twilio.connect import (
    create_twilio_account,
    create_twilio_messaging_channel,
)
from django.apps import apps
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rebac import system_context


class FakeNumberList:
    """Callable-and-listable stand-in for ``client.incoming_phone_numbers``."""

    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows
        self.updates: list[tuple[str, dict[str, Any]]] = []

    def list(self) -> list[Any]:
        return list(self.rows)

    def __call__(self, sid: str) -> Any:
        return SimpleNamespace(update=lambda **kwargs: self.updates.append((sid, kwargs)))


class FakeApplications:
    """Callable-and-creatable stand-in for ``client.applications``."""

    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []
        self.updates: list[tuple[str, dict[str, Any]]] = []

    def create(self, **kwargs: Any) -> Any:
        self.created.append(kwargs)
        return SimpleNamespace(sid=f"AP{len(self.created):032d}")

    def __call__(self, sid: str) -> Any:
        return SimpleNamespace(update=lambda **kwargs: self.updates.append((sid, kwargs)))


class FakeClient:
    """Minimal Twilio REST client double for the flows under test."""

    created: list[dict[str, Any]] = []
    numbers: list[Any] = []
    caller_ids: list[Any] = []
    domains: list[Any] = []

    def __init__(self, sid: str, token: str) -> None:
        self.sid = sid
        self.token = token
        self.api = SimpleNamespace(
            accounts=lambda account_sid: SimpleNamespace(
                fetch=lambda: SimpleNamespace(friendly_name="Fake Account", status="active")
            )
        )
        self.balance = SimpleNamespace(fetch=lambda: SimpleNamespace(balance="10.00", currency="USD"))
        self.incoming_phone_numbers = FakeNumberList(type(self).numbers)
        self.applications = FakeApplications()
        self.outgoing_caller_ids = SimpleNamespace(list=lambda: list(type(self).caller_ids))
        self.sip = SimpleNamespace(domains=SimpleNamespace(list=lambda: list(type(self).domains)))
        self.calls = SimpleNamespace(create=self._create_call)
        self.messages = SimpleNamespace(create=self._create_message)

    def _create_call(self, **kwargs: Any) -> Any:
        type(self).created.append(kwargs)
        return SimpleNamespace(sid=f"CA{len(type(self).created):032d}")

    def _create_message(self, **kwargs: Any) -> Any:
        type(self).created.append(kwargs)
        return SimpleNamespace(sid=f"SM{len(type(self).created):032d}", error_code=None)

    def recordings(self, sid: str) -> Any:
        return SimpleNamespace(fetch=lambda: SimpleNamespace(media_url=f"https://api.twilio.com/{sid}.wav", duration=7))


def _user(username: str) -> Any:
    with system_context(reason="twilio tests setup"):
        return apps.get_model("iam", "User").objects.create(username=username, email=f"{username}@x.test")


def _seed_vendor() -> None:
    vendor_model = apps.get_model("integrate", "Vendor")
    with system_context(reason="twilio tests setup"):
        vendor_model.objects.get_or_create(slug="twilio", defaults={"display_name": "Twilio"})


class TwilioTestCase(TestCase):
    """Shared account fixture over the stubbed vendor client."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        call_command("rebac", "sync", verbosity=0)

    def setUp(self) -> None:
        super().setUp()
        FakeClient.created = []
        FakeClient.numbers = []
        FakeClient.caller_ids = []
        FakeClient.domains = []
        patcher_account = mock.patch.object(TwilioAccountBackend, "client_class", FakeClient)
        patcher_channel = mock.patch.object(TwilioMessagingBackend, "client_class", FakeClient)
        patcher_account.start()
        patcher_channel.start()
        self.addCleanup(patcher_account.stop)
        self.addCleanup(patcher_channel.stop)
        _seed_vendor()
        self.admin = _user("twilio-admin")
        self.account = create_twilio_account(
            self.admin,
            name="Main",
            account_sid="AC" + "0" * 32,
            auth_token="token-secret",
            webhook_base_url="https://connect.example.test",
        )
        with system_context(reason="twilio tests setup"):
            self.account.config = {**self.account.config, "verify_requests": False}
            self.account.save(update_fields=["config", "updated_at"])

    def _voice_user(self, username: str, **fields: Any) -> Any:
        with system_context(reason="twilio tests setup"):
            domain = apps.get_model("twilio", "SipDomain").objects.create(
                account=self.account, subdomain=f"{username}dom", external_id=f"SD{username}"
            )
            return apps.get_model("connect", "VoiceUser").objects.create(
                user=_user(username),
                originate_backend="twilio",
                twilio_account=self.account,
                twilio_username=username.replace("-", ""),
                twilio_domain=domain,
                twilio_client_enabled=True,
                **fields,
            )


class ConnectFlowTests(TwilioTestCase):
    """Account and channel connect flows."""

    def test_account_is_connected_with_encrypted_credential(self) -> None:
        """The connect flow lands a CONNECTED account holding one credential."""

        self.assertEqual(str(self.account.lifecycle), "connected")
        material = self.account.credential_material()
        self.assertEqual(material["username"], "AC" + "0" * 32)
        self.assertEqual(material["password"], "token-secret")

    def test_account_is_visible_to_bridge_scheduler(self) -> None:
        """The account retains Integration's concrete-kind and due-work scopes."""

        now = timezone.now()
        account_model = apps.get_model("twilio", "TwilioAccount")
        with system_context(reason="twilio scheduler test"):
            self.account.next_sync_at = now
            self.account.save(update_fields=["next_sync_at", "updated_at"])
            due = account_model._default_manager.of_concrete_type().due_for_enqueue(
                timestamp=now, stale_before=now,
            )
            self.assertTrue(due.filter(pk=self.account.pk).exists())
            self.account.next_sync_at = None
            self.account.save(update_fields=["next_sync_at", "updated_at"])
            self.assertFalse(due.filter(pk=self.account.pk).exists())

    def test_rejected_credentials_leave_no_rows(self) -> None:
        """A failed probe creates neither a credential nor an account."""

        class RejectingClient(FakeClient):
            def __init__(self, sid: str, token: str) -> None:
                raise RuntimeError("auth failed")

        account_model = apps.get_model("twilio", "TwilioAccount")
        with system_context(reason="twilio tests read"):
            before = account_model._base_manager.count()
        with mock.patch.object(TwilioAccountBackend, "client_class", RejectingClient):
            with self.assertRaises(ValueError):
                create_twilio_account(self.admin, name="Bad", account_sid="AC1", auth_token="x")
        with system_context(reason="twilio tests read"):
            self.assertEqual(account_model._base_manager.count(), before)

    def test_sync_imports_numbers_caller_ids_and_domains(self) -> None:
        """One sync lands every vendor list and pushes webhook URLs."""

        FakeClient.numbers = [
            SimpleNamespace(sid="PN1", phone_number="+15550001111", friendly_name="Main line"),
        ]
        FakeClient.caller_ids = [
            SimpleNamespace(sid="OC1", phone_number="+15559990000", friendly_name="Office"),
        ]
        FakeClient.domains = [
            SimpleNamespace(sid="SD1", domain_name="acme.sip.twilio.com", friendly_name="Acme"),
        ]
        landed = self.account.sync()
        # 4 rows: the DID, its owned-number caller-ID mirror, the verified
        # caller ID, and the SIP domain.
        self.assertEqual(landed, 4)
        with system_context(reason="twilio tests read"):
            number = apps.get_model("twilio", "Number")._base_manager.get(account=self.account)
            self.assertEqual(number.phone_number, "+15550001111")
            caller_ids = list(
                apps.get_model("twilio", "OutgoingCallerId")._base_manager.filter(account=self.account)
            )
            domain = apps.get_model("twilio", "SipDomain")._base_manager.get(account=self.account)
        self.assertEqual(len(caller_ids), 2)  # the verified list + the owned number mirror
        self.assertTrue(any(row.is_default for row in caller_ids))
        self.assertEqual(domain.subdomain, "acme")

    def test_messaging_channel_reuses_the_account_credential(self) -> None:
        """The SMS channel is a messaging.Channel sharing the account's secret."""

        channel = create_twilio_messaging_channel(
            self.admin, account=self.account, name="SMS", from_number="+15550001111"
        )
        self.assertEqual(channel.credential_id, self.account.credential_id)
        self.assertEqual(channel.backend_class, "twilio")


class VoiceWebhookTests(TwilioTestCase):
    """Inbound voice routing over the real URL surface."""

    def _post(self, path: str, data: dict[str, str]) -> Any:
        return self.client.post(path, data)

    def test_inbound_call_rings_the_configured_user(self) -> None:
        """A call to a user-routed DID answers with a client <Dial> and lands in the ledger."""

        agent = self._voice_user("agent-inbound")
        with system_context(reason="twilio tests setup"):
            apps.get_model("twilio", "Number").objects.create(
                account=self.account,
                phone_number="+15550001111",
                external_id="PN1",
                destination="user",
                voice_user=agent,
            )
        response = self._post(
            f"/twilio/voice/{self.account.sqid}",
            {
                "CallSid": "CAinbound1",
                "Caller": "+15551234567",
                "Called": "+15550001111",
                "Direction": "inbound",
                "CallStatus": "ringing",
            },
        )
        self.assertEqual(response.status_code, 200)
        body = response.content.decode()
        self.assertIn("<Dial", body)
        self.assertIn("agentinbound@agent-inbounddom.sip.twilio.com", body)
        with system_context(reason="twilio tests read"):
            leg = apps.get_model("connect", "CallLeg")._base_manager.get(external_id="CAinbound1")
            self.assertEqual(leg.account_id, self.account.pk)
            self.assertIsNotNone(leg.call_id)

    def test_dial_action_advances_to_voicemail(self) -> None:
        """A busy first step advances the walk; voicemail records with the prompt."""

        agent = self._voice_user("agent-walk", voicemail_enabled=True, voicemail_prompt="Leave a message.")
        response = self._post(
            f"/twilio/dial-action/{self.account.sqid}/{agent.sqid}?step=0",
            {"CallSid": "CAwalk1", "CallStatus": "in-progress", "DialCallStatus": "busy"},
        )
        body = response.content.decode()
        self.assertIn("<Record", body)
        self.assertIn("Leave a message.", body)

    def test_dial_action_hangs_up_after_answered_leg(self) -> None:
        """An answered-and-ended leg ends the call instead of ringing on."""

        agent = self._voice_user("agent-answered", voicemail_enabled=True)
        response = self._post(
            f"/twilio/dial-action/{self.account.sqid}/{agent.sqid}?step=0",
            {"CallSid": "CAwalk2", "CallStatus": "in-progress", "DialCallStatus": "completed"},
        )
        self.assertIn("<Hangup", response.content.decode())

    def test_gather_routes_choice_to_extension(self) -> None:
        """A DTMF choice renders the chosen extension's destination."""

        agent = self._voice_user("agent-ivr")
        with system_context(reason="twilio tests setup"):
            callflow = apps.get_model("twilio", "Callflow").objects.create(
                account=self.account,
                name="Main IVR",
                prompt_message="Press one for sales.",
                gather_enabled=True,
            )
            extension = apps.get_model("twilio", "Extension").objects.create(
                account=self.account, number="101", destination="user", voice_user=agent
            )
            apps.get_model("twilio", "CallflowChoice").objects.create(
                callflow=callflow, digits="1", extension=extension
            )
        response = self._post(
            f"/twilio/gather/{callflow.sqid}",
            {"CallSid": "CAivr1", "Digits": "1"},
        )
        self.assertIn("agentivr@agent-ivrdom.sip.twilio.com", response.content.decode())

    def test_recording_status_registers_a_recording(self) -> None:
        """The recording callback creates the ledger recording with API details."""

        self._post(
            f"/twilio/status/{self.account.sqid}",
            {"CallSid": "CArec1", "Caller": "+15551", "Direction": "inbound", "CallStatus": "in-progress"},
        )
        response = self._post(
            f"/twilio/recording-status/{self.account.sqid}",
            {"RecordingSid": "RE1", "CallSid": "CArec1", "RecordingStatus": "completed", "RecordingDuration": "5"},
        )
        self.assertEqual(response.status_code, 204)
        with system_context(reason="twilio tests read"):
            recording = apps.get_model("connect", "Recording")._base_manager.get(external_id="RE1")
            self.assertEqual(recording.media_url, "https://api.twilio.com/RE1.wav")
            self.assertIsNotNone(recording.call_id)

    def test_recording_webhook_retry_is_idempotent(self) -> None:
        """A retried recording callback never mints a second row."""

        for _ in range(2):
            self._post(
                f"/twilio/recording-status/{self.account.sqid}",
                {"RecordingSid": "REdup", "CallSid": "CAdup", "RecordingStatus": "completed"},
            )
        with system_context(reason="twilio tests read"):
            count = apps.get_model("connect", "Recording")._base_manager.filter(external_id="REdup").count()
        self.assertEqual(count, 1)

    def test_signature_validation_rejects_a_forged_request(self) -> None:
        """With verification on, an unsigned webhook is refused."""

        with system_context(reason="twilio tests setup"):
            self.account.config = {**self.account.config, "verify_requests": True}
            self.account.save(update_fields=["config", "updated_at"])
        response = self._post(
            f"/twilio/status/{self.account.sqid}",
            {"CallSid": "CAforged", "CallStatus": "completed"},
        )
        self.assertEqual(response.status_code, 403)
        with system_context(reason="twilio tests read"):
            self.assertFalse(
                apps.get_model("connect", "CallLeg")._base_manager.filter(external_id="CAforged").exists()
            )


class OriginateTests(TwilioTestCase):
    """Click-to-call through the provider dispatch."""

    def test_originate_rings_agent_and_precreates_the_leg(self) -> None:
        """The API call targets the agent's client and the ledger holds the real destination."""

        agent = self._voice_user("agent-originate")
        with system_context(reason="twilio tests"):
            leg = agent.originate("+15559998877")
        self.assertEqual(len(FakeClient.created), 1)
        api_call = FakeClient.created[0]
        self.assertTrue(str(api_call["to"]).startswith("client:agentoriginate@"))
        self.assertIn("<Number", api_call["twiml"])
        self.assertIn("+15559998877", api_call["twiml"])
        self.assertEqual(leg.called_number, "+15559998877")
        self.assertEqual(leg.technical_direction, "outbound_api")
        with system_context(reason="twilio tests read"):
            self.assertIsNotNone(leg.call_id)
            self.assertEqual(leg.call.direction, "outgoing")

    def test_originate_without_endpoint_is_refused(self) -> None:
        """A user with no enabled endpoint cannot be rung."""

        with system_context(reason="twilio tests setup"):
            profile = apps.get_model("connect", "VoiceUser").objects.create(
                user=_user("agent-noendpoint"),
                originate_backend="twilio",
                twilio_account=self.account,
            )
        from django.core.exceptions import ValidationError

        with system_context(reason="twilio tests"), self.assertRaises(ValidationError):
            profile.originate("+15559998877")


class SoftphoneTests(TwilioTestCase):
    """The web-phone backend seam: voice application + client tokens."""

    def _keyed_account(self) -> None:
        with system_context(reason="twilio tests setup"):
            self.account.api_key_sid = "SK" + "1" * 32
            self.account.api_key_secret = "signing-secret"
            self.account.save(update_fields=["api_key_sid", "api_key_secret", "updated_at"])

    def test_ensure_voice_application_provisions_and_repoints(self) -> None:
        """Provisioning creates the app once, then only re-points it."""

        sid = self.account.ensure_voice_application()
        self.assertTrue(sid.startswith("AP"))
        with system_context(reason="twilio tests read"):
            self.account.refresh_from_db()
        self.assertEqual(self.account.voice_app_external_id, sid)
        self.assertEqual(self.account.ensure_voice_application(), sid)

    def test_client_token_mints_for_the_users_identity(self) -> None:
        """A keyed account mints a Voice JWT bound to the user's client identity."""

        self._keyed_account()
        self.account.ensure_voice_application()
        agent = self._voice_user("agent-token")
        payload = self.account.client_token(agent)
        self.assertTrue(str(payload["token"]).startswith("eyJ"))
        self.assertEqual(payload["identity"], "agenttoken@agent-tokendom.sip.twilio.com")
        self.assertTrue(payload["record_calls"])

    def test_browser_phone_without_sip_domain_and_explicit_caller_id(self) -> None:
        """A browser-only user resolves and keeps the purchased caller ID with an extension."""

        self._keyed_account()
        self.account.ensure_voice_application()
        with system_context(reason="twilio tests setup"):
            caller_id = apps.get_model("twilio", "OutgoingCallerId").objects.create(
                account=self.account, number="+12515721615", kind="owned_number", status="validated",
            )
            agent = apps.get_model("connect", "VoiceUser").objects.create(
                user=_user("browseronly"), originate_backend="twilio", twilio_account=self.account,
                twilio_username="browseronly", twilio_client_enabled=True,
                twilio_caller_id=caller_id, twilio_extension_number="201",
            )
            agent.clean()
        self.assertEqual(self.account.client_token(agent)["identity"], "browseronly")
        self.assertEqual(TwilioTelephonyBackend.user_for_uri("client:browseronly"), agent)
        self.assertEqual(agent.twilio_sip_uri(), "")
        self.assertEqual(agent.twilio_caller_id_value(self.account), "+12515721615")
        call = self.account.record_call_event({
            "CallSid": "CAbrowseronly", "From": "client:browseronly", "To": "+3726410562",
            "Direction": "inbound", "CallStatus": "ringing",
        })
        self.assertEqual(call.direction, call.CallDirection.OUTGOING)
        self.assertEqual(call.caller_voice_user_id, agent.pk)
        agent.twilio_sip_enabled = True
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            agent.clean()

    def test_configure_voice_preserves_key_and_rejects_bad_settings(self) -> None:
        """Blank replacement keys retain the encrypted pair; invalid settings never land."""

        from django.core.exceptions import ValidationError

        self._keyed_account()
        with system_context(reason="twilio tests configure"):
            self.account.configure_voice(webhook_base_url="https://new.example.test/")
            self.account.refresh_from_db()
        self.assertEqual(self.account.backend.config().webhook_base_url, "https://new.example.test")
        self.assertEqual(str(self.account.api_key_secret), "signing-secret")
        with self.assertRaisesMessage(ValidationError, "HTTPS origin"):
            self.account.configure_voice(webhook_base_url="http://localhost:8210")
        with self.assertRaises(ValidationError):
            self.account.configure_voice(webhook_base_url="https://good.test", api_key_sid="token", api_key_secret="x")

    def test_client_token_requires_the_api_key(self) -> None:
        """Without an API key pair the token verb refuses with the config hint."""

        from django.core.exceptions import ValidationError

        agent = self._voice_user("agent-nokey")
        with self.assertRaises(ValidationError):
            self.account.client_token(agent)

    def test_app_webhook_routes_extension_and_external(self) -> None:
        """The voice-application webhook routes the dialed value both ways."""

        agent = self._voice_user("agent-approute")
        with system_context(reason="twilio tests setup"):
            apps.get_model("twilio", "Extension").objects.create(
                account=self.account, number="200", destination="user", voice_user=agent
            )
        internal = self.client.post(
            f"/twilio/app/{self.account.sqid}",
            {"CallSid": "CAapp1", "From": "client:agentapproute@agent-approutedom.sip.twilio.com", "To": "200"},
        )
        self.assertIn("agentapproute@agent-approutedom.sip.twilio.com", internal.content.decode())
        external = self.client.post(
            f"/twilio/app/{self.account.sqid}",
            {
                "CallSid": "CAapp2",
                "From": "client:agentapproute@agent-approutedom.sip.twilio.com",
                "To": "+15558887777",
            },
        )
        body = external.content.decode()
        self.assertIn("<Number", body)
        self.assertIn("+15558887777", body)
        self.assertIn('record="record-from-answer-dual"', body)
        self.assertIn('recordingStatusCallback=', body)
        with system_context(reason="twilio tests disable recording"):
            agent.record_calls = False
            agent.save(update_fields=["record_calls"])
        unrecorded = self.client.post(
            f"/twilio/app/{self.account.sqid}",
            {"CallSid": "CAapp3", "From": "client:agentapproute@agent-approutedom.sip.twilio.com", "To": "+15558887777"},
        ).content.decode()
        self.assertNotIn('record="', unrecorded)
        self.assertNotIn('recordingStatusCallback=', unrecorded)


class MessagingTests(TwilioTestCase):
    """SMS/WhatsApp through the messaging owner."""

    def test_inbound_sms_ingests_into_the_channel_thread(self) -> None:
        """An inbound SMS lands as a messaging.Message in the peer's thread."""

        create_twilio_messaging_channel(
            self.admin, account=self.account, name="SMS", from_number="+15550001111"
        )
        response = self.client.post(
            f"/twilio/sms/{self.account.sqid}",
            {
                "MessageSid": "SMin1",
                "From": "+15551234567",
                "To": "+15550001111",
                "Body": "Hello there",
                "SmsStatus": "received",
            },
        )
        self.assertEqual(response.status_code, 200)
        with system_context(reason="twilio tests read"):
            message = apps.get_model("messaging", "Message")._base_manager.get(external_id="SMin1")
            # The map namespaces chat thread keys; the peer identity the
            # adapter owns lives in the thread's creation metadata.
            self.assertEqual(message.thread.metadata.get("peer"), "+15551234567")
            self.assertEqual(str(message.platform), "phone")

    def test_delivery_settles_identity_and_scopes_status_callbacks(self) -> None:
        """Messaging settles the provider SID once; callbacks respect the account."""

        from angee.messaging.delivery import run_message_delivery

        channel = create_twilio_messaging_channel(
            self.admin, account=self.account, name="SMS", from_number="+15550001111"
        )
        self.client.post(
            f"/twilio/sms/{self.account.sqid}",
            {
                "MessageSid": "SMin2",
                "From": "+15551234567",
                "To": "+15550001111",
                "Body": "ping",
                "SmsStatus": "received",
            },
        )
        message_model = apps.get_model("messaging", "Message")
        with system_context(reason="twilio tests setup"):
            inbound = message_model._base_manager.get(external_id="SMin2")
            outbound = message_model._base_manager.create(
                channel=channel,
                thread=inbound.thread,
                platform="phone",
                direction="outbound",
                status="queued",
                external_id="angee-out-1",
                preview="pong",
            )
        run_message_delivery(outbound._meta.label_lower, outbound.pk, "angee-out-1")
        sent = FakeClient.created[-1]
        self.assertEqual(sent["to"], "+15551234567")
        self.assertEqual(sent["from_"], "+15550001111")
        self.assertEqual(sent["body"], "pong")
        with system_context(reason="twilio tests read"):
            outbound.refresh_from_db()
        self.assertEqual(str(outbound.status), "sent")
        self.assertEqual(outbound.external_id, "SM00000000000000000000000000000001")
        retry = run_message_delivery(outbound._meta.label_lower, outbound.pk, "angee-out-1")
        self.assertTrue(retry["skipped"])
        self.assertEqual(len(FakeClient.created), 1)

        other_account = create_twilio_account(
            self.admin,
            name="Other",
            account_sid="AC" + "1" * 32,
            auth_token="other-secret",
        )
        with system_context(reason="twilio tests setup"):
            other_account.config = {**other_account.config, "verify_requests": False}
            other_account.save(update_fields=["config", "updated_at"])
        status = {"MessageSid": outbound.external_id, "MessageStatus": "undelivered"}
        response = self.client.post(f"/twilio/sms-status/{other_account.sqid}", status)
        self.assertEqual(response.status_code, 204)
        with system_context(reason="twilio tests read"):
            outbound.refresh_from_db()
        self.assertEqual(str(outbound.status), "sent")

        response = self.client.post(f"/twilio/sms-status/{self.account.sqid}", status)
        self.assertEqual(response.status_code, 204)
        with system_context(reason="twilio tests read"):
            outbound.refresh_from_db()
        self.assertEqual(str(outbound.status), "failed")

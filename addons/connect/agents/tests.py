"""Analysis reuses native inference owners and retains paid transcripts on failure."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from angee.agents_integrate_openai.backend import OpenAIInferenceBackend
from connect.agents.backends import OpenAITranscriptionBackend
from django.test import TestCase, override_settings


@override_settings(CONNECT_TRANSCRIPTION_PROVIDER="int_test", CONNECT_SUMMARY_MODEL="imd_test",
                   CONNECT_TRANSCRIPTION_MODEL="gpt-4o-mini-transcribe")
class AnalysisTests(TestCase):
    def setUp(self) -> None:
        self.policy = SimpleNamespace(
            enable_transcription=True, enable_summary=True,
            summary_prompt="Summarize the call in speaker's language",
        )
        self.provider = SimpleNamespace(backend=OpenAIInferenceBackend(MagicMock()))
        self.model = MagicMock()
        self.models = {
            "ConnectSettings": MagicMock(current=MagicMock(return_value=self.policy)),
            "InferenceProvider": MagicMock(objects=MagicMock(get=MagicMock(return_value=self.provider))),
            "InferenceModel": MagicMock(objects=MagicMock(get=MagicMock(return_value=self.model))),
        }
        self.get_model = patch("connect.agents.backends.apps.get_model", side_effect=lambda app, name: self.models[name])
        self.get_model.start()
        self.addCleanup(self.get_model.stop)

    def test_retry_reuses_saved_transcript(self) -> None:
        self.model.infer.return_value.response.text = "Agreed to send a quote."
        recording = MagicMock(transcript="Please send a quote.", summary_pending=True)
        result = OpenAITranscriptionBackend().transcribe(recording)
        self.assertEqual(result, ("Please send a quote.", "Agreed to send a quote."))
        recording.download_audio.assert_not_called()
        self.model.infer.assert_called_once()
        self.models["InferenceProvider"].objects.get.assert_not_called()
        prompt = self.model.infer.call_args.args[0][0].parts[0].content
        self.assertIn(self.policy.summary_prompt, prompt)

    def test_summary_failure_preserves_transcript(self) -> None:
        backend = self.provider.backend
        self.model.infer.side_effect = RuntimeError("Summary temporarily unavailable")
        recording = MagicMock(transcript="", sqid="rec_test", call_id=1)
        with patch.object(backend, "client") as client:
            client.return_value.__enter__.return_value.audio.transcriptions.create.return_value.text = "Recorded speech."
            with self.assertRaisesMessage(RuntimeError, "Summary temporarily unavailable"):
                OpenAITranscriptionBackend().transcribe(recording)
        self.assertEqual(recording.transcript, "Recorded speech.")
        recording.save.assert_called_once_with(update_fields=["transcript", "updated_at"])

    def test_transcription_only_does_not_resolve_or_call_summary_model(self) -> None:
        self.policy.enable_summary = False
        recording = MagicMock(transcript="Saved speech.", summary="", summary_pending=False)
        self.assertEqual(OpenAITranscriptionBackend().transcribe(recording), ("Saved speech.", ""))
        self.models["InferenceModel"].objects.get.assert_not_called()

    def test_manual_summary_overrides_automatic_switches(self) -> None:
        self.policy.enable_transcription = self.policy.enable_summary = False
        self.policy.summary_prompt = "List the agreed follow-up in Polish."
        self.model.infer.return_value.response.text = "Oddzwonic jutro."
        recording = MagicMock(transcript="Call tomorrow.", summary_pending=True)
        self.assertEqual(OpenAITranscriptionBackend().transcribe(recording)[1], "Oddzwonic jutro.")
        self.assertIn(self.policy.summary_prompt, self.model.infer.call_args.args[0][0].parts[0].content)

    def test_disabled_automatic_analysis_makes_no_paid_calls(self) -> None:
        self.policy.enable_transcription = self.policy.enable_summary = False
        recording = MagicMock(transcript="", summary="", summary_pending=False)
        self.assertEqual(OpenAITranscriptionBackend().transcribe(recording), ("", ""))
        recording.download_audio.assert_not_called()
        self.models["InferenceProvider"].objects.get.assert_not_called()
        self.model.infer.assert_not_called()

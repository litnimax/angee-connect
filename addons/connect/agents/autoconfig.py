"""Call analysis selection; credentials remain on the inference provider."""

SETTINGS = {
    "CONNECT_TRANSCRIPTION_BACKEND_CLASSES.agents_openai": "connect.agents.backends.OpenAITranscriptionBackend",
    "CONNECT_TRANSCRIPTION_PROVIDER": "",
    "CONNECT_TRANSCRIPTION_MODEL": "gpt-4o-mini-transcribe",
    "CONNECT_SUMMARY_MODEL": "",
}

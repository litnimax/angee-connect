# connect.agents - call analysis through Angee inference

Optional `connect-agents` composes `connect.base` and
`angee.agents_integrate_openai`. It contributes `agents_openai` to the existing
transcription backend registry and owns no credentials or inference catalogue.

The stack selects these settings:

- `CONNECT_TRANSCRIPTION_BACKEND: agents_openai`
- `CONNECT_TRANSCRIPTION_PROVIDER`: the `agents.InferenceProvider` public ID.
- `CONNECT_TRANSCRIPTION_MODEL`: the audio model ID (default `gpt-4o-mini-transcribe`).
- `CONNECT_SUMMARY_MODEL`: an `agents.InferenceModel` public ID.

Create the OpenAI credential through Integrations and attach it to an inference
provider. Secrets use `integrate.Credential` encryption, rotation and connection
policy; never put the key in Connect settings, source or browser storage.
The provider's existing SDK client handles audio transcription. Angee deliberately
excludes audio models from the chat catalogue; summary uses the catalogue model's
native `infer` method and may select a different provider.

Recordings download through `Recording.download_audio`, shared with the authorized
media proxy: provider-scoped authentication and integrate's SSRF-pinned, capped
HTTP transport. Analysis limits audio to 24 MiB. Larger recordings fail explicitly;
chunking and speaker diarization are not implemented. The transcript is persisted
before requesting a summary, so an explicit retry after a summary failure reuses
it. Human notes are never part of the AI write set.

Enable this addon as a native package in the consuming stack, compose and author
migrations for any newly activated framework apps (including `agents`), then
provision. Connect > Connect Settings controls automatic transcription and summary,
both enabled by default, and the summary instruction (default exactly
`Summarize the call in speaker's language`). Summary needs a transcript; the audio
provider is resolved only when no saved transcript exists, and the summary model
is resolved only when summarization is requested.

Existing recordings can be queued using **Make summary** on the recording or
**Analyze recording** on the call. Explicit requests override the automatic
switches. Future recordings dispatch after commit; the standard two-minute beat
task recovers missed dispatches. The recording form exposes queue/errors and
receives native change notifications after completion.

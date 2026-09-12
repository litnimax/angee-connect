# Specs

Functional specifications the addons are built from. Each spec reconstructs a
capability in Angee's own vocabulary: every fact is placed with its owner —
an Angee framework primitive, an Angee base addon, or a `connect.*` addon here.

- [`connect_base.md`](connect_base.md) — the provider-agnostic core:
  call ledger, recordings and transcription, voice-user profiles, provider
  dispatch seams, availability.
- [`connect_twilio.md`](connect_twilio.md) — the Twilio provider addon.

Keep specs current with the addons they describe: a spec is the intended
contract, the code is the implementation, and a mismatch is a defect in one of
them, never something to leave standing.

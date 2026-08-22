# Subprocessor Register

The third parties that process personal data on VoiceOps' behalf. This register
supports the [`data-processing-agreement.md`](./data-processing-agreement.md)
(Section 5) and the privacy approach in [`privacy.md`](./privacy.md).

**Providers are configuration-selectable (ADR-0002).** The stack below is the
current default; STT/TTS/LLM/telephony all sit behind provider abstractions, so a
provider may be added or swapped by configuration without changing agent business
logic. Provider pricing is configuration, not a permanent assumption (ADR-0005).

## Register

| Provider | Purpose | Data categories processed | Region |
|---|---|---|---|
| **Sarvam** | STT (speech→text), Bulbul v3 TTS (text→speech), Sarvam LLM (turn generation) | Caller audio, transcripts, prompt/context text (may contain personal + health data) | India (confirm at contracting) |
| **LiveKit** | Realtime media transport for the live call session | Live audio streams during the call | Configurable / confirm at contracting |
| **Telephony / SIP provider** (abstracted) | PSTN connectivity for inbound and limited outbound calls | Caller phone number, call metadata, call audio in transit | India (India-capable, DLT/TRAI-registered number) |
| **AWS** | Hosting (ECS/Fargate), database (RDS PostgreSQL + pgvector), object storage (S3), secrets (Secrets Manager) | All durable data at rest: recordings, transcripts, memory, account/usage data, secrets | Region selected in-account (India-region preferred) |

The specific telephony provider is intentionally abstracted (`TelephonyProvider`
interface, ADR-0002); the concrete vendor is a configuration + contracting choice
and is recorded here once selected.

## Per-provider requirements

Each active sub-processor must satisfy the following before it processes customer
data in production:

- **Signed DPA / data-protection terms** no less protective than
  [`data-processing-agreement.md`](./data-processing-agreement.md).
- **Provider retention disabled** where the provider offers a retention or logging
  option on request/response content — VoiceOps requests no-retention / zero-data-retention
  handling so provider-side copies of caller audio, transcripts, and prompts are
  not persisted beyond what is needed to serve the request.
- **No model training on customer data** where the provider (e.g. the LLM/STT/TTS
  vendor) could otherwise use content to train models.
- **Least-privilege, per-provider credentials** stored in AWS Secrets Manager,
  rotated, and never in code/logs/prompts/frontend.
- **Region** confirmed and recorded above; in-region (India) hosting preferred to
  minimize cross-border transfer (see DPA Section 10).

## Change management

- Adding, replacing, or removing a sub-processor is a configuration change tracked
  as an architecture-affecting decision (ADR where the seam or default changes).
- Controllers receive advance notice of new or replacement sub-processors and a
  window to object, per [`data-processing-agreement.md`](./data-processing-agreement.md)
  Section 5.

## Related documents

- [`data-processing-agreement.md`](./data-processing-agreement.md) — sub-processor terms
- [`privacy.md`](./privacy.md) — what data is processed and why
- [`../04-decisions/ADR-0002-provider-stack.md`](../04-decisions/ADR-0002-provider-stack.md) — provider abstraction
- [`../04-decisions/ADR-0005-pricing-as-config.md`](../04-decisions/ADR-0005-pricing-as-config.md) — pricing as config

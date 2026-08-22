# VoiceOps — Product Vision

## One line

Create, deploy, and operate AI voice employees for Indian businesses — from one place.

## The problem

Indian businesses (starting with dental and medical clinics) miss calls, lose
bookings, and burn staff time on repetitive phone conversations. Existing
voice-agent tools are too technical, fragmented, English-centric, and expensive
to run at production quality. Real callers speak Telugu and Hindi, mix in English,
interrupt, and expect fast, natural answers.

## The product

VoiceOps lets a non-technical business owner define an "AI employee": what it is
for, how it should behave, what it knows, what actions it may take, when to hand
off to a human, and how success is measured. The platform turns those settings
into a running, versioned voice agent and gives operators full visibility into
every call — transcript, recording, outcome, latency, quality, and cost.

## What makes it different

- **India-native language.** Telugu, Hindi, Indian English, and code-switching
  are first-class, not an afterthought (ADR-0001).
- **Operable economics.** A cost-aware runtime keeps the fleet at ≤ INR 5 per
  connected minute, targeting INR 3–4, with live per-call cost tracking (ADR-0003).
- **Fast and natural.** Streaming pipeline targeting sub-second time-to-first-audio
  (ADR-0006), with barge-in and concise spoken responses.
- **Deterministic where it matters.** The LLM is the last resort, not the default;
  business facts and actions come from configuration, structured state, tools, and
  approved knowledge (ADR-0004).
- **Provider-agnostic.** STT, TTS, LLM, and telephony sit behind abstractions so
  cost and quality can be optimised without rewrites (ADR-0002).
- **Secure and multi-tenant by construction.** Strong tenant isolation, RBAC,
  audit, and configurable retention from day one — important because clinics
  handle sensitive health data.

## Who it is for

- **Business owner** — create an agent that handles real calls without technical setup.
- **Operations manager** — monitor agents, review failed calls, improve outcomes.
- **Technical admin** — connect tools and business APIs, manage permissions.
- **Agency / implementer** — manage agents across multiple client businesses.
- **Security reviewer** — understand data access, controls, and vendor usage.

## Product principles

1. Business-first, not model-first.
2. Deterministic where possible; the LLM is the last resort.
3. Streaming by default; optimise time-to-first-audio.
4. Provider-agnostic behind stable interfaces.
5. Observable by design — every call, turn, tool, and cost is traceable.
6. Least privilege — agents access only explicitly granted tools and data.
7. Version everything that affects behaviour.
8. Optimise with evidence — change providers based on measured cost, quality,
   latency, and reliability.
9. Cost is a first-class constraint, never an afterthought.

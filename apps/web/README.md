# VoiceOps Web (Next.js dashboard)

Placeholder for the control-plane dashboard. Built out from Phase 1 onward
(agent builder, calls, analytics, billing, settings). The UI is a thin client
over the FastAPI control plane in `apps/api` — it must not implement business
rules that belong in the API, and backend authorization remains authoritative.

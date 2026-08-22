"""Simulate an inbound clinic call end-to-end against a running control plane.

No external providers needed — uses the streaming mock STT/LLM/TTS/telephony. It
drives a full streaming call through the runtime and publishes signed durable
events to the control plane's /internal/events, exercising the real persistence,
RLS, audit, and cost-derivation paths (call.ended carries a usage block, which
the control plane prices at the tenant's configured rates — ADR-0005).

Usage (control plane running, org/agent created):

    python simulate_call.py --org <org_id> --agent <agent_id> \
        --control-plane http://localhost:8000 --secret <APP_INTERNAL_EVENT_SECRET> \
        --language en-IN
"""
import argparse

from voiceops_runtime.providers import Language, MockLLM, MockSTT, MockTelephony, MockTTS
from voiceops_runtime.publisher import EventPublisher
from voiceops_runtime.session import CallSession

# Scripted caller turns per language: (text, language_tag).
SCRIPTS = {
    Language.INDIAN_ENGLISH.value: [
        ("hi what are your opening hours", "en-IN"),
        ("great i'd like to book an appointment", "en-IN"),
        ("thanks bye", "en-IN"),
    ],
    Language.HINDI.value: [
        ("clinic kitne baje khula rehta hai", "hi"),
        ("mujhe appointment book karna hai", "hi"),
        ("dhanyavaad bye", "hi"),
    ],
    Language.TELUGU.value: [
        ("clinic enni gantalaku open avutundi", "te"),
        ("naaku appointment book cheyali", "te"),
        ("dhanyavaadalu bye", "te"),
    ],
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org", required=True)
    parser.add_argument("--agent", required=True)
    parser.add_argument("--control-plane", default="http://localhost:8000")
    parser.add_argument("--secret", default="insecure-dev-event-secret-change-me")
    parser.add_argument("--from-number", default="+919000000001")
    parser.add_argument("--to-number", default="+911140000000")
    parser.add_argument("--language", default=Language.INDIAN_ENGLISH.value, choices=list(SCRIPTS.keys()))
    args = parser.parse_args()

    session = CallSession(
        organization_id=args.org,
        agent_id=args.agent,
        from_number=args.from_number,
        to_number=args.to_number,
        stt=MockSTT(SCRIPTS[args.language]),
        llm=MockLLM(),
        tts=MockTTS(),
        telephony=MockTelephony(),
        publisher=EventPublisher(args.control_plane, args.secret),
        greeting_language=args.language,
    )
    call_id = session.run()
    print(f"Simulated {args.language} call complete: call_id={call_id}")
    if session.last_ttfa_ms is not None:
        print(f"TTFA (last turn): {session.last_ttfa_ms} ms (virtual clock)")


if __name__ == "__main__":
    main()

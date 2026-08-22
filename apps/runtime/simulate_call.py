"""Simulate an inbound dental-clinic call end-to-end against a running control plane.

No external providers needed — uses the mock STT/LLM/TTS/telephony. It drives a
full call through the runtime and publishes signed durable events to the control
plane's /internal/events, exercising the real persistence + RLS + audit path.

Usage (with the control plane running and an org/agent created):

    python simulate_call.py --org <org_id> --agent <agent_id> \
        --control-plane http://localhost:8000 --secret <APP_INTERNAL_EVENT_SECRET>
"""
import argparse

from voiceops_runtime.providers import MockLLM, MockSTT, MockTelephony, MockTTS
from voiceops_runtime.publisher import EventPublisher
from voiceops_runtime.session import CallSession


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org", required=True)
    parser.add_argument("--agent", required=True)
    parser.add_argument("--control-plane", default="http://localhost:8000")
    parser.add_argument("--secret", default="insecure-dev-event-secret-change-me")
    parser.add_argument("--from-number", default="+919000000001")
    parser.add_argument("--to-number", default="+911140000000")
    args = parser.parse_args()

    caller_script = [
        "Hi, what are your opening hours?",
        "Great, I'd like to book an appointment.",
        "Thanks, bye!",
    ]
    session = CallSession(
        organization_id=args.org,
        agent_id=args.agent,
        from_number=args.from_number,
        to_number=args.to_number,
        stt=MockSTT(caller_script),
        llm=MockLLM(),
        tts=MockTTS(),
        telephony=MockTelephony(),
        publisher=EventPublisher(args.control_plane, args.secret),
    )
    call_id = session.run()
    print(f"Simulated call complete: call_id={call_id}")


if __name__ == "__main__":
    main()

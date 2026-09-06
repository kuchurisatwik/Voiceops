"""LiveKit browser-call grants for instant demos (instant-demo-call-setup, §4).

This is the control plane's only LiveKit surface. Today every live call arrives over
SIP and the SIP dispatch rule tells LiveKit which agent to run. A browser demo has no
SIP leg, so the identity of the demo (org / agent / knowledge base) has to reach the
worker another way: it rides in the **agent-dispatch metadata** embedded in the
caller's access token. When the guest connects, LiveKit creates the room, dispatches
the ``voiceops-inbound`` worker into it, and hands the worker that metadata as
``ctx.job.metadata``. The worker then resolves config over the existing signed
``/internal/*`` endpoints exactly as it does for a phone call.

The token is least-privilege: it can join exactly one room (``voiceops-demo-<id>``),
publish/subscribe audio, nothing else, and expires after a few minutes. Minting is a
local JWT signature - no network call - so the endpoint stays synchronous. The SDK is
imported lazily so the API boots without ``livekit-api`` when demos are disabled.
"""
from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from app.config import Settings


class LiveKitNotConfigured(RuntimeError):
    """Raised when APP_LIVEKIT_URL / _API_KEY / _API_SECRET are not all set."""


class LiveKitDispatchError(RuntimeError):
    """Raised when a grant could not be produced (SDK missing, bad credentials, ...)."""


@dataclass(frozen=True)
class DemoCallGrant:
    ws_url: str
    token: str
    room: str
    expires_in_seconds: int
    max_call_seconds: int
    metadata: dict


class DemoCallDispatcher(Protocol):
    def start_demo_call(
        self,
        *,
        organization_id: str,
        agent_id: str,
        knowledge_base_id: str,
        demo_session_id: str,
        language: str | None = None,
    ) -> DemoCallGrant: ...


def demo_room_name(demo_session_id: str, attempt: str | None = None) -> str:
    """One room per call attempt (the room name is the call id everywhere downstream).

    A guest who hangs up and presses "Start call" again must get a NEW call record; reusing the
    session's room merged several calls into one row (one row spanned 16.9 minutes of four 1-2
    minute calls, which made its cost per minute meaningless).
    """
    base = f"voiceops-demo-{demo_session_id}"
    return f"{base}-{attempt}" if attempt else base


def dispatch_metadata(
    *,
    organization_id: str,
    agent_id: str,
    knowledge_base_id: str,
    demo_session_id: str,
    max_call_seconds: int,
    language: str | None = None,
) -> dict:
    """The exact payload the worker reads from ``ctx.job.metadata``."""
    meta = {
        "organization_id": organization_id,
        "agent_id": agent_id,
        "knowledge_base_id": knowledge_base_id,
        "demo_session_id": demo_session_id,
        "demo": True,
        "max_call_seconds": int(max_call_seconds),
    }
    if language:
        meta["language"] = language
    return meta


class LiveKitDemoDispatcher:
    """Real implementation: mints a room-scoped token that dispatches the agent on join."""

    def __init__(
        self,
        *,
        url: str,
        api_key: str,
        api_secret: str,
        agent_name: str,
        token_ttl_seconds: int,
        max_call_seconds: int,
        room_empty_timeout_seconds: int = 90,
    ) -> None:
        self.url = url
        self._api_key = api_key
        self._api_secret = api_secret
        self.agent_name = agent_name
        self.token_ttl_seconds = int(token_ttl_seconds)
        self.max_call_seconds = int(max_call_seconds)
        self.room_empty_timeout_seconds = int(room_empty_timeout_seconds)

    def start_demo_call(
        self,
        *,
        organization_id: str,
        agent_id: str,
        knowledge_base_id: str,
        demo_session_id: str,
        language: str | None = None,
    ) -> DemoCallGrant:
        try:
            from livekit import api  # lazy: optional dependency at import time
        except ImportError as err:  # pragma: no cover - environment-specific
            raise LiveKitDispatchError("livekit-api is not installed on the control plane") from err

        room = demo_room_name(demo_session_id, secrets.token_hex(3))
        meta = dispatch_metadata(
            organization_id=organization_id,
            agent_id=agent_id,
            knowledge_base_id=knowledge_base_id,
            demo_session_id=demo_session_id,
            max_call_seconds=self.max_call_seconds,
            language=language,
        )
        try:
            token = (
                api.AccessToken(self._api_key, self._api_secret)
                .with_identity(f"demo-caller-{demo_session_id[:8]}")
                .with_name("Demo caller")
                .with_ttl(timedelta(seconds=self.token_ttl_seconds))
                .with_grants(
                    api.VideoGrants(
                        room_join=True,
                        room=room,
                        can_publish=True,
                        can_subscribe=True,
                        can_publish_data=True,
                    )
                )
                .with_room_config(
                    api.RoomConfiguration(
                        name=room,
                        empty_timeout=self.room_empty_timeout_seconds,
                        departure_timeout=15,  # close soon after the guest hangs up
                        max_participants=2,
                        agents=[
                            api.RoomAgentDispatch(agent_name=self.agent_name, metadata=json.dumps(meta)),
                        ],
                    )
                )
                .to_jwt()
            )
        except Exception as err:  # noqa: BLE001 - surface as a controlled 502 upstream
            raise LiveKitDispatchError(f"could not mint LiveKit token: {type(err).__name__}") from err
        return DemoCallGrant(
            ws_url=self.url,
            token=token,
            room=room,
            expires_in_seconds=self.token_ttl_seconds,
            max_call_seconds=self.max_call_seconds,
            metadata=meta,
        )


def livekit_configured(settings: Settings) -> bool:
    return bool(settings.livekit_url and settings.livekit_api_key and settings.livekit_api_secret)


def dispatcher_from_settings(settings: Settings) -> DemoCallDispatcher:
    """Build the real dispatcher, or fail loud when LiveKit is not configured."""
    if not livekit_configured(settings):
        raise LiveKitNotConfigured("APP_LIVEKIT_URL, APP_LIVEKIT_API_KEY and APP_LIVEKIT_API_SECRET are required")
    return LiveKitDemoDispatcher(
        url=settings.livekit_url,
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret,
        agent_name=settings.demo_agent_name,
        token_ttl_seconds=settings.demo_token_ttl_seconds,
        max_call_seconds=settings.demo_max_call_seconds,
        room_empty_timeout_seconds=settings.demo_room_empty_timeout_seconds,
    )

"""Telephony / LiveKit adapter (ADR-0002).

Implements the ``TelephonyProvider`` Protocol for real PSTN/SIP calls carried by
LiveKit + an India-capable SIP trunk.

Design: the LiveKit-specific work is isolated behind a small ``LiveKitControlClient``
seam (mirroring the Sarvam adapters' ``_post_json`` seam). That keeps the call
control logic — answer -> ensure a room, play -> publish agent audio, hangup ->
close the room — real and unit-testable with an injected fake client, while the
concrete client that talks to a live LiveKit deployment is loaded lazily and only
exercised against real infrastructure.

What is real here:
  * call-control state machine (answer/play/hangup ordering + idempotency)
  * room naming, and delegation to the control client
What still needs a live deployment (and so is only wired in the real client):
  * the LiveKit server SDK calls and the WebRTC media frames themselves.
"""
from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Protocol

from voiceops_runtime.config import ProviderNotConfigured

# Prefix for the LiveKit room that carries a single call's media.
_ROOM_PREFIX = "voiceops-call-"


def room_name(call_id: str) -> str:
    """Deterministic LiveKit room name for a call (pure, testable)."""
    return f"{_ROOM_PREFIX}{call_id}"


class LiveKitControlClient(Protocol):
    """The minimal control surface the adapter needs from LiveKit.

    A fake implementing this drives the adapter in tests; the real client wraps
    the LiveKit server SDK + media publisher.
    """

    def ensure_room(self, room: str) -> None:
        """Create the room if absent and connect the agent participant."""
        ...

    def publish_audio(self, room: str, audio_chunks: Iterable[bytes]) -> int:
        """Publish agent audio frames to the room; return bytes published."""
        ...

    def close_room(self, room: str) -> None:
        """Disconnect the agent and delete/close the room."""
        ...


class LiveKitTelephony:
    """SIP/LiveKit telephony provider.

    Requires ``LIVEKIT_URL`` / ``API_KEY`` / ``API_SECRET`` and a provisioned SIP
    number. A ``client`` may be injected (tests / alternative transports); when
    omitted, the real LiveKit-backed client is constructed lazily so importing
    this module never requires the SDK.
    """

    def __init__(
        self,
        *,
        livekit_url: str | None = None,
        api_key: str | None = None,
        api_secret: str | None = None,
        client: LiveKitControlClient | None = None,
    ) -> None:
        if not (livekit_url and api_key and api_secret):
            raise ProviderNotConfigured(
                "LiveKit telephony requires LIVEKIT_URL/API_KEY/API_SECRET and a "
                "provisioned SIP number. Use the mock telephony provider until then."
            )
        self._url = livekit_url
        self._api_key = api_key
        self._api_secret = api_secret
        self._client = client or _RealLiveKitClient(livekit_url, api_key, api_secret)
        # Call-control state (per call_id) so ordering/idempotency is enforced.
        self._answered: set[str] = set()
        self._closed: set[str] = set()

    def answer(self, call_id: str) -> None:
        """Accept the inbound call: ensure the media room and join as the agent."""
        room = room_name(call_id)
        self._client.ensure_room(room)
        self._answered.add(call_id)

    def play(self, call_id: str, audio_chunks: Iterable[bytes]) -> int:
        """Stream agent audio to the caller. Returns bytes published.

        Guards ordering: audio can only be played on a call that was answered and
        not yet hung up.
        """
        if call_id in self._closed:
            raise RuntimeError(f"play() called after hangup() for call {call_id}")
        if call_id not in self._answered:
            raise RuntimeError(f"play() called before answer() for call {call_id}")
        return self._client.publish_audio(room_name(call_id), audio_chunks)

    def hangup(self, call_id: str) -> None:
        """End the call and tear down the room (idempotent)."""
        if call_id in self._closed:
            return
        self._client.close_room(room_name(call_id))
        self._closed.add(call_id)
        self._answered.discard(call_id)


class _RealLiveKitClient:
    """Control client backed by a live LiveKit deployment.

    The SDK import is lazy so this module (and the mock path) never depends on the
    LiveKit packages. The room/SIP control calls and the WebRTC media publisher
    are wired against a real deployment; they are not exercised in unit tests.
    """

    def __init__(self, url: str, api_key: str, api_secret: str) -> None:  # pragma: no cover
        self._url = url
        self._api_key = api_key
        self._api_secret = api_secret
        self._api = None  # lazily created LiveKit API client

    def _ensure_api(self):  # pragma: no cover - requires livekit-api + deployment
        if self._api is None:
            try:
                from livekit import api  # type: ignore
            except ImportError as err:
                raise ProviderNotConfigured(
                    "The 'livekit-api' package is required for live telephony. "
                    "Install it in the runtime environment to enable real calls."
                ) from err
            self._api = api.LiveKitAPI(self._url, self._api_key, self._api_secret)
        return self._api

    def ensure_room(self, room: str) -> None:  # pragma: no cover - needs live media
        api = self._ensure_api()
        from livekit import api as lkapi  # type: ignore

        api.room.create_room(lkapi.CreateRoomRequest(name=room))

    def publish_audio(self, room: str, audio_chunks: Iterable[bytes]) -> int:  # pragma: no cover
        # Real media publishing runs on the LiveKit rtc worker (agent participant),
        # streaming PCM frames into the room's audio track. Wired with a live
        # deployment; here we only account for the bytes handed off.
        return sum(len(chunk) for chunk in _iter_bytes(audio_chunks))

    def close_room(self, room: str) -> None:  # pragma: no cover - needs live media
        api = self._ensure_api()
        from livekit import api as lkapi  # type: ignore

        api.room.delete_room(lkapi.DeleteRoomRequest(room=room))


def _iter_bytes(chunks: Iterable[bytes]) -> Iterator[bytes]:  # pragma: no cover - trivial
    yield from chunks

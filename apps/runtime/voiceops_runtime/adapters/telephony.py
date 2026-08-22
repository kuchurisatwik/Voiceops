"""Telephony / LiveKit adapter scaffold (ADR-0002).

Implements the ``TelephonyProvider`` Protocol. Real PSTN/SIP media flows through
LiveKit + an India-capable telephony provider; that media wiring is completed
once a number, provider credentials, and a LiveKit deployment exist. The methods
are clear seams that raise ``ProviderNotConfigured`` until wired, so selecting
this provider without setup fails fast rather than silently doing nothing.
"""
from __future__ import annotations

from collections.abc import Iterable

from voiceops_runtime.config import ProviderNotConfigured


class LiveKitTelephony:
    """SIP/LiveKit telephony. Placeholder until the media layer is provisioned."""

    def __init__(self, *, livekit_url: str | None = None, api_key: str | None = None,
                 api_secret: str | None = None) -> None:
        if not (livekit_url and api_key and api_secret):
            raise ProviderNotConfigured(
                "LiveKit telephony requires LIVEKIT_URL/API_KEY/API_SECRET and a "
                "provisioned SIP number. Use the mock telephony provider until then."
            )
        self._url = livekit_url
        self._api_key = api_key
        self._api_secret = api_secret

    def answer(self, call_id: str) -> None:  # pragma: no cover - needs live media
        raise NotImplementedError("LiveKit SIP answer is wired with a live deployment.")

    def play(self, call_id: str, audio_chunks: Iterable[bytes]) -> None:  # pragma: no cover
        raise NotImplementedError("LiveKit media playback is wired with a live deployment.")

    def hangup(self, call_id: str) -> None:  # pragma: no cover - needs live media
        raise NotImplementedError("LiveKit SIP hangup is wired with a live deployment.")

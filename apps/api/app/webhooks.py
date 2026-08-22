"""Webhook signature, timestamp, and replay verification (T-2).

Reusable across providers (telephony, payments, integrations). Phase 1 telephony
webhook handlers MUST call ``verify_webhook`` before processing any event. The
per-provider signing secret comes from the secret manager, never the payload.

Verification steps:
  1. Timestamp freshness (reject stale requests → limits replay window).
  2. HMAC-SHA256 signature over ``timestamp.body`` using constant-time compare.
  3. Replay cache (caller supplies a store; Redis in production) rejects a
     previously-seen signature within the freshness window.
"""
import hashlib
import hmac
import time
from collections.abc import Callable

DEFAULT_TOLERANCE_SECONDS = 300  # 5 minutes


class WebhookVerificationError(Exception):
    """Raised when a webhook fails verification. Handlers should return 400."""


def compute_signature(secret: str, timestamp: str, body: bytes) -> str:
    """HMAC-SHA256 over ``timestamp.body`` — the value a provider would send."""
    signed_payload = timestamp.encode("utf-8") + b"." + body
    return hmac.new(secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()


def verify_webhook(
    *,
    secret: str,
    body: bytes,
    signature: str,
    timestamp: str,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
    now: float | None = None,
    seen_signature: Callable[[str], bool] | None = None,
) -> None:
    """Verify a webhook or raise ``WebhookVerificationError``.

    ``seen_signature`` is an optional callback that records the signature and
    returns True if it was already seen (replay). Back it with Redis in prod.
    """
    now = time.time() if now is None else now

    # 1. Timestamp freshness (bounds the replay window and rejects stale/forged).
    try:
        ts = float(timestamp)
    except (TypeError, ValueError) as err:
        raise WebhookVerificationError("Invalid timestamp") from err
    if abs(now - ts) > tolerance_seconds:
        raise WebhookVerificationError("Timestamp outside tolerance window")

    # 2. Signature (constant-time comparison to avoid timing oracles).
    expected = compute_signature(secret, timestamp, body)
    if not hmac.compare_digest(expected, signature or ""):
        raise WebhookVerificationError("Signature mismatch")

    # 3. Replay protection.
    if seen_signature is not None and seen_signature(signature):
        raise WebhookVerificationError("Replay detected")

"""Recording storage abstraction with short-TTL signed URLs.

The security review requires recordings to be private and reachable only through
backend-minted, short-lived signed URLs after an RBAC + tenant-ownership check.
This module defines a provider interface with:

- ``LocalSignedUrlProvider``: dev/test implementation. Object keys are namespaced
  by tenant; "signed URLs" are HMAC-signed tokens with an expiry, verified by a
  local download endpoint. No real bytes are served in Phase 1 skeleton.
- (Production) An S3 implementation issues ``generate_presigned_url`` against a
  private, SSE-KMS bucket. Same interface, swapped by config — no caller changes.

Object key convention (tenant-namespaced): ``{org}/{yyyy}/{mm}/{call_id}.ogg``
"""
import hashlib
import hmac
import time
from typing import Protocol
from urllib.parse import urlencode


def build_object_key(organization_id: str, call_id: str, when_epoch: float | None = None) -> str:
    t = time.gmtime(when_epoch if when_epoch is not None else time.time())
    return f"{organization_id}/{t.tm_year:04d}/{t.tm_mon:02d}/{call_id}.ogg"


class SignedUrlProvider(Protocol):
    def signed_download_url(self, storage_key: str, *, ttl_seconds: int = 300) -> str: ...


class LocalSignedUrlProvider:
    """HMAC-token signed URLs for local development/testing."""

    def __init__(self, secret: str, base_url: str = "http://localhost:8000") -> None:
        self._secret = secret.encode("utf-8")
        self._base_url = base_url.rstrip("/")

    def _sign(self, storage_key: str, expires: int) -> str:
        msg = f"{storage_key}:{expires}".encode()
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def signed_download_url(self, storage_key: str, *, ttl_seconds: int = 300) -> str:
        expires = int(time.time()) + ttl_seconds
        sig = self._sign(storage_key, expires)
        query = urlencode({"key": storage_key, "expires": expires, "sig": sig})
        return f"{self._base_url}/internal/recordings/download?{query}"

    def verify(self, storage_key: str, expires: int, sig: str) -> bool:
        if expires < int(time.time()):
            return False
        return hmac.compare_digest(self._sign(storage_key, expires), sig)

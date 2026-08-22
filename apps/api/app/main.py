"""VoiceOps control-plane API application factory."""
from fastapi import FastAPI, Query, Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings
from app.logging_config import configure_logging
from app.routers import (
    agents,
    analytics,
    auth,
    calls,
    events,
    goals,
    knowledge,
    phone_numbers,
    tools,
)
from app.storage import LocalSignedUrlProvider

# Reject request bodies larger than this to limit abuse/DoS (G-9).
MAX_BODY_BYTES = 1 * 1024 * 1024  # 1 MiB

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        # Enforce a maximum request body size where the client declares it.
        content_length = request.headers.get("content-length")
        if content_length is not None and content_length.isdigit() and int(content_length) > MAX_BODY_BYTES:
            return JSONResponse(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                content={"detail": "Request body too large"},
            )
        response = await call_next(request)
        for header, value in _SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        return response


def create_app() -> FastAPI:
    # Loading settings triggers the weak-secret startup guard (CR-2). In a
    # deployed environment with a default/short key this raises before serving.
    settings = get_settings()
    app = FastAPI(
        title="VoiceOps API",
        version="0.1.0",
        description="Control plane for the VoiceOps AI voice-agent platform (Phase 0).",
    )
    app.add_middleware(SecurityMiddleware)

    @app.get("/health", tags=["system"])
    def health() -> dict:
        return {"status": "ok", "environment": settings.environment}

    configure_logging()

    @app.get("/internal/recordings/download", tags=["internal"])
    def download_recording(
        key: str = Query(...), expires: int = Query(...), sig: str = Query(...)
    ):
        """Verify a signed recording URL. In Phase 1 this returns a placeholder;
        Phase 1.5 streams bytes from the private, KMS-encrypted object store."""
        provider = LocalSignedUrlProvider(settings.recording_url_secret, settings.public_base_url)
        if not provider.verify(key, expires, sig):
            return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": "Invalid or expired URL"})
        return {"status": "ok", "storage_key": key, "note": "byte streaming lands in Phase 1.5"}

    app.include_router(auth.router)
    app.include_router(agents.router)
    app.include_router(phone_numbers.router)
    app.include_router(calls.router)
    app.include_router(events.router)
    app.include_router(tools.router)
    app.include_router(goals.router)
    app.include_router(knowledge.router)
    app.include_router(analytics.router)
    return app


app = create_app()

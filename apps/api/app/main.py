"""VoiceOps control-plane API application factory."""
# Settings read .env through pydantic, but a few knobs are read straight from the environment
# (the embedding provider, for one), so .env is loaded into os.environ first and one file
# configures the whole process. Real environment variables always win.
try:  # pragma: no cover - a missing dotenv just means .env is not read
    from dotenv import load_dotenv as _load_dotenv

    _load_dotenv(override=False)
except Exception:  # noqa: BLE001
    pass

import logging
import mimetypes
import pathlib
import time
import uuid
from urllib.parse import urlparse

from fastapi import FastAPI, Query, Request, status
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings
from app.logging_config import configure_logging
from app.observability import metrics
from app.routers import (
    agents,
    analytics,
    audit,
    auth,
    billing,
    calls,
    compliance,
    demo,
    events,
    goals,
    knowledge,
    members,
    phone_numbers,
    requests,
    roles,
    tools,
)
from app.storage import LocalSignedUrlProvider

# Header used to correlate a request across logs/metrics/traces.
REQUEST_ID_HEADER = "X-Request-ID"

# Reject request bodies larger than this to limit abuse/DoS (G-9).
MAX_BODY_BYTES = 1 * 1024 * 1024  # 1 MiB

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}

# Strict CSP for API/JSON responses: they are never rendered as documents, so
# lock everything down.
_CSP_STRICT = "default-src 'none'; frame-ancestors 'none'"

# Functional CSP for served HTML/JS surfaces (the operator console at /app and the
# API docs). Allows same-origin assets/fetch, the Tailwind Play CDN (needs
# unsafe-eval) and Swagger's CDN, inline config/styles, and Google Fonts.
def build_web_csp(livekit_url: str | None = None) -> str:
    """Web CSP; when LiveKit is configured, the browser demo call may reach that one host.

    The livekit-client bundle is loaded from the already-allowed jsdelivr origin (pinned
    version), so ``script-src`` does not change. Only ``connect-src`` widens, and only to
    the configured LiveKit host (wss for signalling, https for its validation endpoint).
    """
    connect = ["'self'"]
    if livekit_url:
        host = urlparse(livekit_url).netloc or livekit_url.strip()
        if host:
            connect += [f"wss://{host}", f"https://{host}"]
    return (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.tailwindcss.com https://cdn.jsdelivr.net; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data: https:; "
        "media-src 'self' blob: data:; "
        "connect-src " + " ".join(connect) + "; "
        "frame-ancestors 'none'"
    )


_CSP_WEB = build_web_csp()
_WEB_PATH_PREFIXES = ("/app", "/docs", "/redoc", "/openapi.json")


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
        # HTML/JS surfaces need a functional policy; everything else stays strict.
        is_web = request.url.path.startswith(_WEB_PATH_PREFIXES)
        response.headers.setdefault(
            "Content-Security-Policy",
            build_web_csp(get_settings().livekit_url) if is_web else _CSP_STRICT,
        )
        return response


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """Assign a request id, record request count + latency, echo the id back.

    Keeps a stable correlation id on every response so logs/metrics/traces can be
    joined. This is the seam where OpenTelemetry spans get created in production.
    """

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex
        request.state.request_id = request_id
        start = time.perf_counter()
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        # Route template (not the raw path) keeps label cardinality bounded.
        route = request.scope.get("route")
        path = getattr(route, "path", request.url.path)
        metrics.inc(
            "voiceops_http_requests_total",
            method=request.method,
            path=path,
            status=str(response.status_code),
        )
        metrics.observe("voiceops_http_request_duration_ms", elapsed_ms)
        response.headers[REQUEST_ID_HEADER] = request_id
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
    app.add_middleware(ObservabilityMiddleware)

    @app.get("/health", tags=["system"])
    def health() -> dict:
        return {"status": "ok", "environment": settings.environment}

    @app.get("/metrics", tags=["system"], response_class=PlainTextResponse)
    def prometheus_metrics() -> str:
        """Prometheus exposition endpoint (in-process registry for now)."""
        return metrics.render()

    @app.get("/dashboard", tags=["system"])
    def dashboard() -> RedirectResponse:
        """Backwards-compat: the dashboard now lives at the full console (/app)."""
        return RedirectResponse(url="/app/")

    configure_logging()

    @app.on_event("startup")
    def _warm_embeddings() -> None:
        """Load a real embedding model before the first caller needs it.

        The multilingual model takes about 11 seconds to load from disk. Built lazily, that wait
        lands on whoever asks the first knowledge question - mid-call. Warming it in the background
        at startup costs nothing and never blocks serving: a failure here leaves retrieval to fall
        back exactly as it would have, and is logged rather than raised.
        """
        import os
        import threading

        if (os.environ.get("VOICEOPS_EMBED_PROVIDER") or "mock").strip().lower() == "mock":
            return  # the hashed stand-in loads instantly; nothing to warm

        def _load() -> None:
            try:
                from app.knowledge.embeddings import default_embedding_provider

                default_embedding_provider().embed("warm up")
                logging.getLogger(__name__).info("embedding provider warmed")
            except Exception:  # noqa: BLE001 - never stop the API starting over this
                logging.getLogger(__name__).exception("embedding provider failed to warm")

        threading.Thread(target=_load, name="embed-warmup", daemon=True).start()

    @app.get("/internal/recordings/download", tags=["internal"])
    def download_recording(
        key: str = Query(...), expires: int = Query(...), sig: str = Query(...)
    ):
        """Serve a recording via a short-TTL signed URL (local dev provider).

        The HMAC signature is verified first, then the file is streamed from the
        local recordings directory. A missing file returns 404 (graceful) so the
        UI shows "not available" instead of erroring. Production swaps in a
        private, KMS-encrypted object store behind the same signed-URL interface.
        """
        provider = LocalSignedUrlProvider(settings.recording_url_secret, settings.public_base_url)
        if not provider.verify(key, expires, sig):
            return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": "Invalid or expired URL"})
        base = pathlib.Path(settings.recordings_dir).resolve()
        target = (base / key).resolve()
        # Path-traversal guard: the resolved target must stay inside the base dir.
        if target != base and base not in target.parents:
            return JSONResponse(status_code=status.HTTP_403_FORBIDDEN, content={"detail": "Invalid key"})
        if not target.is_file():
            return JSONResponse(status_code=status.HTTP_404_NOT_FOUND, content={"detail": "Recording not available"})
        media_type = mimetypes.guess_type(target.name)[0] or "audio/ogg"
        return FileResponse(str(target), media_type=media_type, filename=target.name)

    app.include_router(auth.router)
    app.include_router(agents.router)
    app.include_router(phone_numbers.router)
    app.include_router(calls.router)
    app.include_router(events.router)
    app.include_router(tools.router)
    app.include_router(goals.router)
    app.include_router(roles.router)
    app.include_router(requests.router)
    app.include_router(knowledge.router)
    app.include_router(analytics.router)
    app.include_router(billing.router)
    app.include_router(compliance.router)
    app.include_router(members.router)
    app.include_router(audit.router)
    if settings.demo_enabled:
        app.include_router(demo.router)  # public self-serve demo (no auth)

    # Same-origin operator console (Stitch-designed SPA). html=True serves
    # index.html at /app/; hash routing handles deep links client-side.
    web_dir = pathlib.Path(__file__).parent / "web"
    app.mount("/app", StaticFiles(directory=str(web_dir), html=True), name="app")
    return app


app = create_app()

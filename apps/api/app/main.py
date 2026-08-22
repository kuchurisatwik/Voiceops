"""VoiceOps control-plane API application factory."""
import pathlib
import time
import uuid

from fastapi import FastAPI, Query, Request, status
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings
from app.logging_config import configure_logging
from app.observability import metrics
from app.routers import (
    agents,
    analytics,
    auth,
    billing,
    calls,
    compliance,
    events,
    goals,
    knowledge,
    members,
    phone_numbers,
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
_CSP_WEB = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.tailwindcss.com https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: https:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'"
)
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
            "Content-Security-Policy", _CSP_WEB if is_web else _CSP_STRICT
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
    app.include_router(billing.router)
    app.include_router(compliance.router)
    app.include_router(members.router)

    # Same-origin operator console (Stitch-designed SPA). html=True serves
    # index.html at /app/; hash routing handles deep links client-side.
    web_dir = pathlib.Path(__file__).parent / "web"
    app.mount("/app", StaticFiles(directory=str(web_dir), html=True), name="app")
    return app


app = create_app()

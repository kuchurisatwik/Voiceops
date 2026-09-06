"""Publishes durable call events to the control plane, HMAC-signed.

Signature scheme matches the control plane's verifier (app/webhooks.py):
HMAC-SHA256 over ``timestamp.body`` with the shared secret, sent as headers
X-Signature and X-Timestamp -- implemented once in http_client.signed_post, which
also stamps every body with a fresh nonce so back-to-back identical events inside
the same second are not rejected as replays.

Two ways to publish:

* ``publish(event)``        synchronous. Posts on the calling thread over the shared
                            keep-alive client and returns the control plane's reply.
                            Used by the simulator/session path and for the final
                            events at shutdown (call ``flush()`` first to keep order).
* ``publish_async(event)``  non-blocking. Enqueues onto a bounded FIFO drained by ONE
                            daemon thread that posts sequentially over the keep-alive
                            connection, so telemetry never contends with the audio
                            loop or with itself. Once the queue holds ``max_queue``
                            (default 500) events new ones are dropped and counted.
                            It never raises.
* ``flush(timeout)``        waits until every queued event has been posted or failed.
"""
from __future__ import annotations

import logging
import queue
import threading

from voiceops_runtime import http_client

TIMEOUT_ENV = "VOICEOPS_EVENT_TIMEOUT_S"

log = logging.getLogger("voiceops.runtime.events")


def _should_log(count: int) -> bool:
    """Log the first occurrence, then every 50th, so a dead control plane cannot flood the log."""
    return count == 1 or count % 50 == 0


class EventPublisher:
    DEFAULT_MAX_QUEUE = 500
    _STOP = object()

    def __init__(self, control_plane_url: str, secret: str, *, timeout_s: float | None = None,
                 max_queue: int = DEFAULT_MAX_QUEUE) -> None:
        self._url = control_plane_url.rstrip("/") + "/internal/events"
        self._secret = secret.encode("utf-8")
        self.timeout_s = (
            timeout_s if timeout_s is not None
            else http_client.timeout_from_env(TIMEOUT_ENV, http_client.DEFAULT_EVENT_TIMEOUT_S)
        )
        self.max_queue = max_queue
        self._queue: queue.Queue = queue.Queue(maxsize=max_queue)
        self._cond = threading.Condition()
        self._pending = 0  # queued + in flight
        self._published = 0
        self._failed = 0
        self._dropped = 0
        self._closed = False
        self._thread: threading.Thread | None = None

    # --- counters -------------------------------------------------------------

    @property
    def dropped(self) -> int:
        """Events discarded because the queue was full (or the publisher was closed)."""
        return self._dropped

    @property
    def failed(self) -> int:
        """Queued events the control plane did not accept (deadline, network, non-2xx)."""
        return self._failed

    @property
    def published(self) -> int:
        """Queued events the control plane accepted."""
        return self._published

    @property
    def pending(self) -> int:
        """Events queued or in flight right now."""
        with self._cond:
            return self._pending

    def stats(self) -> dict:
        with self._cond:
            return {"published": self._published, "failed": self._failed,
                    "dropped": self._dropped, "pending": self._pending}

    # --- synchronous path -------------------------------------------------------

    def publish(self, event: dict) -> dict:
        """Post ``event`` now, on this thread, and return the control plane's reply.

        Raises ``http_client.ControlPlaneError`` subclasses on failure (callers that
        must not fail wrap it). Runs outside the async queue: call ``flush()`` first
        when ordering against queued events matters (shutdown).
        """
        return http_client.signed_post(self._url, event, self._secret, self.timeout_s)

    # --- asynchronous path ------------------------------------------------------

    def publish_async(self, event: dict) -> bool:
        """Queue ``event`` for the background thread; returns False if it was dropped.

        Never blocks on the network and never raises into the caller.
        """
        try:
            with self._cond:
                if self._closed:
                    self._dropped += 1
                    return False
                try:
                    self._queue.put_nowait(event)
                except queue.Full:
                    self._dropped += 1
                    if _should_log(self._dropped):
                        log.warning("event queue full (%d); dropped %d event(s) so far",
                                    self.max_queue, self._dropped)
                    return False
                self._pending += 1
                self._ensure_thread()
            return True
        except Exception:  # noqa: BLE001 - telemetry must never take down a live call
            return False

    def flush(self, timeout: float = 5.0) -> bool:
        """Block until every queued event has been posted or failed, or ``timeout`` seconds pass.

        Returns True when the queue drained in time.
        """
        with self._cond:
            return self._cond.wait_for(lambda: self._pending == 0, timeout=timeout)

    def close(self, timeout: float = 5.0) -> bool:
        """Flush, then stop the drain thread; later ``publish_async`` calls are dropped.

        Returns the ``flush`` result.
        """
        drained = self.flush(timeout)
        with self._cond:
            self._closed = True
            thread = self._thread
        if thread is not None and thread.is_alive():
            try:
                self._queue.put_nowait(self._STOP)
            except queue.Full:
                return drained  # backlog still draining; the daemon thread stops with the process
            thread.join(timeout)
        return drained

    def _ensure_thread(self) -> None:
        """Start the single drain thread on first use (caller holds ``_cond``)."""
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._drain, name="voiceops-event-publisher", daemon=True)
            self._thread.start()

    def _drain(self) -> None:
        while True:
            item = self._queue.get()
            if item is self._STOP:
                return
            try:
                http_client.signed_post(self._url, item, self._secret, self.timeout_s)
                with self._cond:
                    self._published += 1
            except Exception as err:  # noqa: BLE001 - one bad event must not stop the drain
                with self._cond:
                    self._failed += 1
                    failed = self._failed
                if _should_log(failed):
                    kind = item.get("event_type", "?") if isinstance(item, dict) else "?"
                    log.warning("event %s not published (%d failure(s) so far): %s", kind, failed, err)
            finally:
                with self._cond:
                    self._pending -= 1
                    self._cond.notify_all()

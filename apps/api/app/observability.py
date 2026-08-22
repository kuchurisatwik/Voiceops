"""Lightweight observability primitives (R4).

Provides request/trace correlation and an in-process metrics registry exposed in
Prometheus text format. This is intentionally dependency-free so it runs and
tests everywhere; it is the seam where OpenTelemetry + a real Prometheus client
(and Sentry) are wired for production without changing call sites.
"""
from __future__ import annotations

import threading
from collections import defaultdict


class MetricsRegistry:
    """Minimal thread-safe counters + histograms with Prometheus text output."""

    def __init__(self) -> None:
        self._counters: dict[tuple[str, tuple[tuple[str, str], ...]], float] = defaultdict(float)
        self._hist_sum: dict[str, float] = defaultdict(float)
        self._hist_count: dict[str, int] = defaultdict(int)
        self._lock = threading.Lock()

    def inc(self, name: str, value: float = 1.0, **labels: str) -> None:
        key = (name, tuple(sorted(labels.items())))
        with self._lock:
            self._counters[key] += value

    def observe(self, name: str, value: float) -> None:
        with self._lock:
            self._hist_sum[name] += value
            self._hist_count[name] += 1

    def reset(self) -> None:
        with self._lock:
            self._counters.clear()
            self._hist_sum.clear()
            self._hist_count.clear()

    def render(self) -> str:
        """Render current metrics in Prometheus exposition text format."""
        lines: list[str] = []
        with self._lock:
            for (name, labels), value in sorted(self._counters.items()):
                label_str = ",".join(f'{k}="{v}"' for k, v in labels)
                suffix = f"{{{label_str}}}" if label_str else ""
                lines.append(f"{name}{suffix} {value}")
            for name, total in sorted(self._hist_sum.items()):
                lines.append(f"{name}_sum {total}")
                lines.append(f"{name}_count {self._hist_count[name]}")
        return "\n".join(lines) + ("\n" if lines else "")


# Process-wide registry. Swap/augment with an OTel meter provider in production.
metrics = MetricsRegistry()
